"""codex-agent-tracker — session log watching and turn/announcement bookkeeping.
"""
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path




def latest_session_id(kind: str, cwd: str | None = None, codex_home: str | None = None) -> str:
    """Return the newest session identifier for a runtime."""
    root = session_root_for_kind(kind, codex_home)
    if not root.is_dir():
        return ""
    try:
        files = sorted(
            (p for p in root.rglob("*.jsonl") if p.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
    except Exception:
        return ""
    wanted_cwd = str(Path(cwd).resolve()) if cwd else ""
    for path in files:
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    item = json.loads(line)
                    if item.get("type") != "session_meta":
                        continue
                    payload = item.get("payload") or {}
                    session_cwd = payload.get("cwd") or ""
                    if wanted_cwd and session_cwd:
                        try:
                            if str(Path(session_cwd).resolve()) != wanted_cwd:
                                break
                        except Exception:
                            if session_cwd != cwd:
                                break
                    return payload.get("id") or ""
        except Exception:
            continue
    return ""


def initialize_session_watch(state: dict) -> None:
    """Initialize offsets for existing session logs."""
    if state.get("session_watch_initialized"):
        return
    offsets = state.setdefault("session_offsets", {})
    for path in list_session_files():
        try:
            offsets[str(path)] = path.stat().st_size
        except Exception:
            continue
    state["session_watch_initialized"] = True
    append_log(f"session watch initialized files={len(offsets)}")


def bind_native_turn_to_launch(state: dict, path: Path, runtime_id: str) -> bool:
    """Claim the first Codex rollout for its live launch during the start scan.

    Parameters: state - tracker state with registered launch feature keys;
        path - native rollout; runtime_id - parsed exact conversation ID.
    Returns: whether the registry now owns the rollout for the matched launch.
    """
    print(f"state={object.__repr__(state)} path={path} runtime_id={runtime_id}", file=sys.stderr)
    kind = session_kind(path)
    feature_keys = {agent.get("feature_key") for agent in tracked_agents(state) if agent.get("kind") == kind}
    matches = []
    for row in list_sessions():
        env = row.get("launch_env") or {}
        home = env.get("CODEX_HOME")
        command = row.get("launch_command") or []
        prompt = row.get("copy_prompt")
        if (row.get("kind") != kind or row.get("runtime_session_id") or not home
                or not env.get("ACC_FEATURE_KEY") or env["ACC_FEATURE_KEY"] not in feature_keys
                or not prompt or not command or not command[-1].startswith(prompt)
                or not path.is_relative_to(Path(home).expanduser() / "sessions")):
            continue
        # Reuse the launcher validation, including the account, creation time,
        # predecessor exclusion and unique opening prompt or native goal.
        if lookup_runtime_session_id(kind, str(row.get("project_path") or ""), env, entry=row) == runtime_id:
            matches.append(row)
    result = len(matches) == 1 and bool(persist_runtime_session_id_for_entry(matches[0], runtime_id))
    print(result, file=sys.stderr)
    return result


def best_agent_for_session(state: dict, path: Path, cwd: str | None) -> dict:
    """Match native conversations by thread and selected account, never cwd.

    Non-native legacy log paths retain explicit-token and cwd compatibility.
    """
    kind = session_kind(path)
    context = state.get("session_context", {}).get(str(path), {})
    native_id = re.search(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl$", path.name)
    session_id = context.get("session_id") or (native_id.group(1) if native_id else "")
    if session_id:
        # Retargeted rollout copies can share an inode across account homes.
        # Validate the selected account path, not its resolved inode or cwd,
        # even when an older watcher already cached a binding for this copy.
        feature_keys = set()
        for row in list_sessions():
            env = row.get("launch_env") or {}
            home = env.get("CODEX_HOME") or ""
            if (row.get("runtime_session_id") == session_id and home
                    and path.is_relative_to(Path(home).expanduser() / "sessions")):
                feature_keys.add(env.get("ACC_FEATURE_KEY") or "")
        candidates = [a for a in tracked_agents(state)
                      if a.get("feature_key") and a.get("feature_key") in feature_keys]
        if candidates:
            return next((a for a in candidates if not a.get("discovered")), candidates[-1])
        stale = state.get("session_agent_tokens", {}).pop(str(path), None)
        if stale:
            append_log(f"foreign session binding discarded token={stale} path={path}")
        return {}
    bound_token = state.get("session_agent_tokens", {}).get(str(path), "")
    bound = state.get("agents", {}).get(bound_token) if bound_token else None
    if isinstance(bound, dict) and bound.get("kind") == kind:
        return bound
    agents = [
        agent
        for agent in tracked_agents(state)
        if agent.get("kind") == kind
    ]
    turn_id = state.get("session_context", {}).get(str(path), {}).get("turn_id", "")
    if turn_id:
        for agent in reversed(agents):
            if agent.get("active_turn") and agent.get("active_turn_id") == turn_id:
                return agent
    if cwd:
        exact = [agent for agent in agents if agent.get("cwd") == cwd]
        if exact:
            return exact[-1]
    if agents:
        return agents[-1]
    if kind == "qwen":
        return {
            "label": "Local",
            "voice": "af_heart",
            "codex_home": str(Path.home() / ".codex-qwen"),
        }
    if kind == "api":
        return {
            "label": "API",
            "voice": "af_aoede",
            "codex_home": str(Path.home() / ".codex-api"),
        }
    return {
        "label": "Codex",
        "voice": "af_aoede",
        "codex_home": str(Path.home() / ".codex"),
    }


def queue_item_status(state: dict, queue_id: str) -> str:
    """Return the current status of a queue item."""
    if not queue_id:
        return ""
    for item in state.get("qwen_queue", []):
        if item.get("id") == queue_id:
            return item.get("status", "")
    return ""


def rearm_finish_announcement(state: dict, *keys: str) -> None:
    """Allow a new completion announcement for the given dedupe keys.

    announce_finish_once() deduplicates duplicate turn-complete notifications
    by key, but interactive sessions reuse the agent token as that key for
    every turn, so the entry recorded for the first prompt silenced every
    later prompt of the session (within the 1-hour expiry). Dropping the keys
    when a new turn starts scopes the dedupe to a single turn: bursts of
    duplicate notifications for one turn stay silent while the next prompt's
    completion speaks again.

    Args:
        state: The current tracker state dictionary.
        keys: Dedupe keys to drop; empty and unknown keys are ignored.
    """
    announcements = state.get("finish_announcements") or {}
    for key in keys:
        if key and announcements.pop(key, None) is not None:
            append_log(f"finish announce rearmed key={key}")


def mark_agent_turn_started(state: dict, agent: dict, path: Path, context: dict) -> bool:
    """Mark a native turn active and record running work before later events in the scan.

    Parameters: state - mutable tracker state; agent - matched tracked agent; path - native transcript; context - parsed session lifecycle metadata.
    Returns: True when a new active turn was accepted, False for duplicate or historical starts.
    """
    print(f"state={state} agent={agent} path={path} context={context}")
    token = agent.get("token", "")
    turn_id = context.get("turn_id") or ""
    for stored in state.get("agents", {}).values():
        if stored is agent or (token and stored.get("token") == token):
            if turn_id and stored.get("active_turn") and stored.get("active_turn_id") == turn_id:
                print(False)
                return False
            if turn_id and context.get("last_completed_turn_id") == turn_id:
                print(False)
                return False
            if (
                stored.get("kind") in CODEX_FAMILY_KINDS
                and stored.get("active_turn")
                and not stored.get("active_turn_id")
            ):
                # UserPromptSubmit arrived first; bind its existing timer to
                # the JSONL turn without replacing the hook's start instant.
                stored["active_turn_id"] = turn_id
                state.setdefault("session_agent_tokens", {})[str(path)] = stored.get(
                    "token", ""
                )
                append_log(
                    f"Codex session turn bound to hook token={stored.get('token', '')} "
                    f"turn_id={turn_id or '-'}"
                )
                print(False)
                return False
            if queue_item_status(state, stored.get("queue_id", "")) in {"done", "failed", "cancelled"}:
                stored["queue_id"] = ""
            stored["active_turn"] = True
            started = parse_time(context.get("task_started_at"))
            stored["active_started_at"] = started.isoformat() if started else now()
            stored["active_turn_id"] = turn_id
            stored.pop("session_completion_pending_hook", None)
            stored.pop("session_completion_turn_id", None)
            stored["show_until"] = None
            state.setdefault("session_agent_tokens", {})[str(path)] = stored.get("token", "")
            rearm_finish_announcement(state, stored.get("queue_id", ""), stored.get("token", ""))
            claim_all_agents_finished(hook_running_snapshot(state, state_dir=STATE_DIR), state_dir=STATE_DIR)
            print(True)
            return True
    print(False)
    return False


def mark_agent_turn_completed(state: dict, agent: dict, path: Path, context: dict) -> bool:
    """End the native session timer and reserve the turn for a Stop hook.

    Parameters: state - locked tracker state; agent - matched active agent;
        path - native rollout; context - parsed turn metadata and outcome.
    Returns: whether the native completion closed a tracked turn.
    """
    print(f"state={object.__repr__(state)} agent={object.__repr__(agent)} path={path} context={object.__repr__(context)}")
    token = agent.get("token") or state.setdefault("session_agent_tokens", {}).get(str(path), "")
    for stored in state.get("agents", {}).values():
        if stored is agent or (token and stored.get("token") == token):
            if not stored.get("active_turn") and not stored.get("active_turn_id"):
                print(False)
                return False
            stored["active_turn"] = False
            stored["active_completed_at"] = now()
            # The session watcher may reach task_complete before the Stop hook.
            # Preserve that turn for the hook without speaking from JSONL.
            stored["session_completion_pending_hook"] = True
            stored["session_completion_turn_id"] = stored.get("active_turn_id") or context.get("turn_id") or ""
            stored["active_turn_id"] = ""
            stored["show_until"] = now()
            stored["session_completion_status"] = int(context.get("workflow_outcome") == "Interrupted")
            print(True)
            return True
    print(False)
    return False


def stop_rate_limited_turns(
    state: dict, *, status: dict | None = None, at: float | None = None
) -> int:
    """End unbound tracked turns whose own account has exhausted its quota.

    Native conversation turns end only through their own lifecycle events.
    Account quota can change while a request still runs or automatically
    resumes; the publisher owns the temporary RATE presentation.

    Parameters: state - mutable tracker state; status - optional quota document;
        at - optional reference epoch seconds.
    Returns: number of unbound turns ended by account quota.
    """
    print(f"state={object.__repr__(state)} status={status} at={at}")
    document = read_rate_limit_status() if status is None else status
    moment = time.time() if at is None else float(at)
    stopped = 0
    for agent in state.get("agents", {}).values():
        if not isinstance(agent, dict) or not agent.get("active_turn"):
            continue
        if agent.get("active_turn_id"):
            continue
        limited = timer_for_kind(
            str(agent.get("kind") or ""),
            instance=agent.get("codex_instance"),
            status=document,
            now=moment,
        )
        if limited is None:
            continue
        agent["active_turn"] = False
        completed_at = now()
        agent["active_completed_at"] = completed_at
        agent["active_turn_id"] = ""
        agent["show_until"] = completed_at
        agent["rate_limited_turn_at"] = agent.get("active_started_at")
        agent["rate_limited_turn_deadline"] = limited.deadline
        stopped += 1
        append_log(
            f"rate limit ended turn token={agent.get('token', '')} "
            f"kind={agent.get('kind', '')} instance={agent.get('codex_instance', '')}"
        )
    print(stopped)
    return stopped


def migrate_rate_limit_announcements(announcements: dict) -> None:
    """Retain prior announcements when upgrading session keys to account keys.

    Parameters: announcements - persistent mutable speech deduplication ledger.
    Returns: None.
    """
    print(f"announcements={announcements}")
    for old_key, timestamp in list(announcements.items()):
        parts = old_key.rsplit(":", 2)
        if len(parts) != 3:
            continue
        session, kind, instance = parts
        key = rate_limit_instance_key({"kind": kind, "codex_instance": instance})
        record = announcements.setdefault(key, {"announced_at": timestamp, "sessions": []})
        if isinstance(record, dict):
            record["sessions"] = sorted(set(record.get("sessions") or []) | {session})
        announcements.pop(old_key)
    print(None)


def recovered_rate_limit_instance(rows: list[dict], status: dict, at: datetime, announcement: dict | None) -> bool:
    """Require consistent positive recovery across an instance's observed sessions.

    Parameters: rows - all published sessions on the instance; status - quota data;
        at - reference UTC instant; announcement - saved episode and observed blockers.
    Returns: True only when every session proves recovery and the account is unblocked.
    """
    print(f"rows={rows} status={object.__repr__(status)} at={at} announcement={announcement}")
    blockers = set(announcement.get("sessions") or []) if isinstance(announcement, dict) else set()
    observed = {str(row.get("tmux_name") or "") for row in rows}
    result = bool(rows) and blockers.issubset(observed)
    for row in rows:
        if row.get("phase") not in {"RUNNING", "DONE"}:
            result = False
            break
        if capture_pane_tail(str(row.get("tmux_name") or "")) is None:
            result = False
            break
        if timer_for_kind(str(row.get("kind") or ""), instance=row.get("codex_instance"),
                          status=status, now=at.timestamp()) is not None:
            result = False
            break
    print(result)
    return result


def announce_rate_limits_once(state: dict, registry_rows: list[dict]) -> int:
    """Queue speech once per rate-limit episode under the tracker state lock.

    Parameters: state - mutable tracker state; registry_rows - launch metadata.
    Returns: count of rate-limit announcements queued this tick.
    """
    print(f"state={object.__repr__(state)}, registry_rows={object.__repr__(registry_rows)}", file=sys.stderr)
    _result = _announce_rate_limits_once_impl(state, registry_rows)
    print(_result, file=sys.stderr)
    return _result

def _announce_rate_limits_once_impl(state: dict, registry_rows: list[dict]) -> int:
    """Queue speech once per rate-limit episode under the tracker state lock.

    Parameters: state - mutable tracker state; registry_rows - launch metadata.
    Returns: count of rate-limit announcements queued this tick.
    """
    print(f"state={object.__repr__(state)} registry_rows={object.__repr__(registry_rows)}")
    snapshot = read_status_snapshot()
    if snapshot.get("completion_claim_deferred"):
        print(0)
        return 0
    at = datetime.fromisoformat(now())
    try:
        age = (at - datetime.fromisoformat(snapshot.get("updated_at") or "")).total_seconds()
    except (TypeError, ValueError):
        age = float("inf")
    if not 0 <= age <= 30:
        print(0)
        return 0
    announcements = state.setdefault("rate_limit_announcements", {})
    migrate_rate_limit_announcements(announcements)
    combined_rates = read_status_snapshot(STATE_DIR / "all-finished-transition.json").get("combined_rates", {})
    imported = state.setdefault("combined_rate_announcements", {})
    for key, record in combined_rates.items():
        stamp = record["announced_at"]
        if imported.get(key) != stamp and stamp <= snapshot["updated_at"]:
            imported[key] = stamp
            if stamp >= announcements.get(key, {}).get("announced_at", ""):
                announcements[key] = record
    status = read_rate_limit_status()
    agents = state.get("agents") or {}
    announced = 0
    groups = {}
    for row in snapshot.get("entries") or []:
        name = str(row.get("tmux_name") or "")
        if not name or name.startswith(RATE_LIMIT_PROBE_TMUX_PREFIX):
            continue
        key = rate_limit_instance_key(row)
        groups.setdefault(key, []).append(row)
    for key, rows in groups.items():
        blocked = [(row, rate_limit_announcement_deadline(row, status, at, capture=capture_pane_tail)) for row in rows]
        blocked = [(row, deadline) for row, deadline in blocked if deadline is not None]
        if not blocked:
            if recovered_rate_limit_instance(rows, status, at, announcements.get(key)):
                announcements.pop(key, None)
            continue
        if key in announcements:
            record = announcements[key]
            last_reset = record.get("reset_at") if isinstance(record, dict) else None
            # A known reset followed by a new timed block is enough to rearm,
            # even if a previously blocked terminal has since closed.
            new_window = (
                isinstance(last_reset, (int, float))
                and 0 < last_reset <= at.timestamp()
                and any(deadline > at.timestamp() for _, deadline in blocked)
            )
            if not new_window:
                if isinstance(record, dict):
                    record["sessions"] = sorted(set(record.get("sessions") or []) | {
                        str(row.get("tmux_name") or "") for row, _ in blocked
                    })
                continue
        if not agent_tts_available():
            continue
        # A quiet sibling cannot suppress an eligible session, and a healthy
        # sibling cannot clear an episode while any other session is blocked.
        candidate = None
        for row, deadline in blocked:
            reg = next((item for item in registry_rows if item.get("tmux_name") == row.get("tmux_name")), {})
            env = reg.get("launch_env") or {}
            if str(env.get("ATTS_SUPPRESS_ANNOUNCEMENTS") or "").lower() not in TRUTHY:
                candidate = row, deadline, env
                break
        if candidate is None:
            continue
        row, deadline, env = candidate
        agent = agents.get(row.get("run_token")) or {}
        message = rate_limit_announcement_text(row, deadline, at)
        speech = rate_limit_speech_text(message, deadline, at)
        engine_args = ["voice", "--text", speech, "--voice", agent.get("voice") or voice_for_kind(str(row.get("kind") or ""), env)]
        home = agent.get("codex_home") or env.get("CODEX_HOME")
        if home:
            engine_args.extend(["--codex-home", str(home)])
        pid = agent.get("pid")
        spawn_agent_tts(engine_args, terminal_pid=pid, announce_workspace=False)
        announcements[key] = {
            "announced_at": at.isoformat(),
            "reset_at": max(deadline for _, deadline in blocked),
            "sessions": sorted({str(item.get("tmux_name") or "") for item, _ in blocked}),
        }
        announced += 1
        append_log(f"queued rate limit announce key={key} deadline={deadline} text={message}")
    print(announced)
    return announced


def announce_finish_once(
    state: dict,
    key: str,
    label: str,
    voice: str,
    codex_home: str,
    project_name: str = "",
    current_project_path: str = "",
    task_description: str = "",
    completion_message: str = "",
    model_name: str = "",
    feature_key: str = "",
    terminal_pid: int | None = None,
) -> None:
    """Queue one completion announcement per agent turn.

    Args:
        feature_key: The agent's launch session key; scopes the spoken feature
            label lookup to this session so a concurrent launch in the same
            project cannot substitute its own task into this announcement.
        terminal_pid: Tracked process whose terminal owns this announcement.
    """
    if not key or not label or not voice:
        return
    announcements = state.setdefault("finish_announcements", {})
    current = datetime.now(timezone.utc)
    for stored_key, timestamp in list(announcements.items()):
        parsed = parse_time(timestamp)
        if parsed and (current - parsed).total_seconds() > 3600:
            announcements.pop(stored_key, None)
    if key in announcements:
        return
    announcements[key] = now()
    kwargs = {}
    if terminal_pid is not None:
        kwargs["terminal_pid"] = terminal_pid
    if completion_message.strip():
        kwargs["completion_message"] = completion_message.strip()
    else:
        # No explicit message (normal ca/qa/ka turns): speak the feature label
        # the launch already summarized for the terminal title, so the spoken
        # finish matches the title from a single OpenRouter call.
        stored = stored_completion_message(
            project_name, current_project_path, feature_key
        )
        if stored:
            kwargs["completion_message"] = stored
    if model_name.strip():
        kwargs["model_name"] = model_name.strip()
    announce_finish_async(
        label,
        voice,
        codex_home,
        project_name,
        current_project_path,
        task_description,
        **kwargs,
    )


def interrupt_qwen_wrapper_after_turn(agent: dict, reason: str) -> None:
    """Interrupt a Qwen wrapper after its tracked turn completes."""
    if agent.get("kind") != "qwen" or not (agent.get("queue_id") or agent.get("followup_chain")):
        return
    child_pid = int(agent.get("child_pid") or 0)
    if child_pid > 0 and pid_alive(child_pid):
        try:
            os.kill(child_pid, signal.SIGINT)
            append_log(f"interrupt qwen child pid={child_pid} wrapper_pid={agent.get('pid')} reason={reason}")
            return
        except Exception as exc:
            append_log(f"interrupt qwen child failed pid={child_pid}: {exc}")
    wrapper_pid = int(agent.get("pid") or 0)
    if wrapper_pid <= 0 or not pid_alive(wrapper_pid):
        return
    try:
        pgid = os.getpgid(wrapper_pid)
        if pgid > 0 and pgid != os.getpgrp():
            os.killpg(pgid, signal.SIGINT)
            append_log(f"interrupt qwen wrapper pgid={pgid} pid={wrapper_pid} reason={reason}")
            return
    except Exception as exc:
        append_log(f"interrupt qwen wrapper pgid failed pid={wrapper_pid}: {exc}")
    try:
        os.kill(wrapper_pid, signal.SIGINT)
        append_log(f"interrupt qwen wrapper pid={wrapper_pid} reason={reason}")
    except Exception as exc:
        append_log(f"interrupt qwen wrapper failed pid={wrapper_pid}: {exc}")


def queue_qwen_interrupt(state: dict, agent: dict, reason: str) -> None:
    """Record a pending Qwen wrapper interrupt."""
    token = agent.get("token") or ""
    if not token:
        return
    state.setdefault("pending_qwen_interrupts", {})[token] = {
        "requested_at": now(),
        "reason": reason,
    }


def process_pending_qwen_interrupts(state: dict) -> None:
    """Process pending Qwen wrapper interrupts."""
    pending = state.setdefault("pending_qwen_interrupts", {})
    for token, item in list(pending.items()):
        agent = state.get("agents", {}).get(token)
        if not agent:
            pending.pop(token, None)
            continue
        pid = int(agent.get("pid") or 0)
        if pid <= 0 or not pid_alive(pid):
            pending.pop(token, None)
            continue
        interrupt_qwen_wrapper_after_turn(agent, item.get("reason", "pending-turn-complete"))
        pending.pop(token, None)


def spawn_pending_qwen_interrupt_processor(delay: float = 0.4) -> None:
    """Start a detached pending-interrupt processor."""
    try:
        subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "process-pending-qwen-interrupts",
                "--delay",
                str(delay),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        append_log("queued pending qwen interrupt processor")
    except Exception as exc:
        append_log(f"queue pending qwen interrupt processor failed: {exc}")


def announce_prompt_start_async(agent: dict) -> None:
    """Queue a spoken start announcement for a follow-up prompt.

    Like the launch-time announcement, this is detached so speech never blocks
    agent work or the monitor tick. Reusing the "start" event keeps the wording
    (and the cached waveform) identical to the launch announcement, so every
    prompt of a session gets the same started/done announcement pair.

    Parameters: agent - tracked agent supplying voice and terminal metadata.
    Returns: None.
    """
    print(f"agent={object.__repr__(agent)}", file=sys.stderr)
    voice = agent.get("voice", "")
    label = voice_label(agent.get("agent_display", ""), agent.get("label", ""), agent.get("kind", ""))
    if not voice or not label:
        print(None, file=sys.stderr)
        return
    # A new window may still be on the launch desktop; name where it is going.
    workspace = settling_session_workspace(str(agent.get("feature_key") or ""))
    spawn_agent_tts(
        [
            "announce",
            "--event",
            "start",
            "--voice",
            voice,
            "--codex-home",
            agent.get("codex_home", ""),
            "--label",
            label,
            "--project-name",
            agent.get("project_name", ""),
            "--model-name",
            agent.get("model_name", ""),
            *(["--workspace", str(workspace)] if workspace is not None else []),
        ],
        terminal_pid=int(agent.get("child_pid") or agent.get("pid") or 0),
        playback_deduped=True,
    )
    append_log(f"queued prompt start announce label={label} project={agent.get('project_name', '')}")

    print(None, file=sys.stderr)


def announce_prompt_started(state: dict, path: Path, context: dict) -> None:
    """Announce a new native prompt when the scanner observes it first.

    Parameters: state - locked tracker state; path - native rollout; context -
        parsed session identity, turn identity and continuation status.
    Returns: None.
    """
    print(f"state={object.__repr__(state)} path={path} context={object.__repr__(context)}", file=sys.stderr)
    cwd = context.get("cwd")
    agent = best_agent_for_session(state, path, cwd)
    if not agent.get("token"):
        append_log(f"prompt start ignored untracked kind={session_kind(path)} cwd={cwd or ''}")
    elif mark_agent_turn_started(state, agent, path, context):
        label = agent.get("label") or AGENT_TYPES.get(session_kind(path), AGENT_TYPES["codex"])["display"]
        append_log(f"prompt start {label} cwd={cwd or ''}")
        if not context.get("workflow_continuation"):
            announce_prompt_start_async(agent)
    print(None, file=sys.stderr)


def complete_agent_turn_from_session(state: dict, path: Path, context: dict) -> None:
    """Update tracked turn, workflow display and queue state for an observed end.

    Parameters: state - tracker state; path - native rollout; context - matched session context.
    Returns: None.
    """
    print(f'state={object.__repr__(state)} path={path} context={object.__repr__(context)}')
    agent = best_agent_for_session(state, path, context.get("cwd"))
    if not agent.get("token"):
        append_log(f"turn complete ignored untracked kind={session_kind(path)} cwd={context.get('cwd') or ''}")
        print(None)
        return
    completed = mark_agent_turn_completed(state, agent, path, context)
    queue_id = agent.get("queue_id", "")
    if queue_id:
        for item in state.get("qwen_queue", []):
            if item.get("id") == queue_id and item.get("status") in {"queued", "running"}:
                item["status"] = "done"
                item["finished_at"] = now()
                append_log(f"queue complete {queue_id} status=0 source=session")
                break
    if completed:
        finish_agent_workflow(agent, context.get('task_completed_at') or now(),
                              context.get('workflow_outcome', 'Complete'))
        kind = session_kind(path)
        append_log(f"session turn complete awaiting end hook token={agent.get('token', '')} kind={kind}")
        if kind == "qwen":
            queue_qwen_interrupt(state, agent, "session-task-complete")
    print(None)
