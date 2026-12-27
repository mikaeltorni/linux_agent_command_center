"""agent_status_publisher.py — rate-limit and finished/question announcements.
"""
from __future__ import annotations
import sys

import fcntl
import json
import math
import os
import re
import shutil
import subprocess
import time
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    require_task_start,
    strip_live_text_box_draft,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    capture_pane_tail,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
    parse_iso_timestamp,
)




def rate_limit_announcement_deadline(row: dict, status: dict, at: datetime, *, capture: Callable[[str], str | None] = capture_pane_tail, model: str = "") -> float | None:
    """Resolve genuine throttling evidence and its optional reset deadline.

    Parameters: row - published lifecycle entry; status - account quota document;
        at - reference UTC instant; capture - pane reader for provider error evidence;
        model - session model scoping provider quota pools such as Antigravity's.
    Returns: reset epoch, zero for a limit without timing, or None without evidence.
    """
    print(f"row=<session> status={object.__repr__(status)} at={at} capture={capture} model={model}", file=sys.stderr)
    result = None
    if row.get("phase") == "RATE" and "rate_speech_deadline" in row:
        deadline = row["rate_speech_deadline"]
        if deadline is not None and (deadline == 0 or deadline > at.timestamp()):
            result = deadline
    elif row.get("phase") == "RATE":
        reason = row.get("phase_reason")
        if reason == "auto-continue-reset":
            try:
                deadline = datetime.fromisoformat(row.get("queued_reset_at") or "").timestamp()
                if deadline > at.timestamp():
                    result = deadline
            except (TypeError, ValueError):
                pass
        elif reason == "rate-limit-poller":
            timer = timer_for_kind(
                str(row.get("kind") or ""), instance=row.get("codex_instance"),
                status=status, now=at.timestamp(), model=model,
            )
            if timer is not None:
                result = float(timer.deadline)
        elif reason == "provider-error":
            pane = capture(str(row.get("tmux_name") or ""))
            if pane is not None:
                error = provider_error_message(pane)
                if error and is_rate_limit_error(error):
                    result = 0.0
    print(result, file=sys.stderr)
    return result


def rate_limit_instance_key(row: dict) -> str:
    """Identify the shared harness account independently of terminal sessions.

    Parameters: row - lifecycle identity containing kind and optional CX account.
    Returns: stable harness/account key matching the terminal's instance identity.
    """
    print("row=<session>", file=sys.stderr)
    kind = str(row.get("kind") or "")
    instance = str(row.get("codex_instance") or "1") if kind == "codex" else "1"
    result = f"{kind}:{instance}"
    print("result=<account>", file=sys.stderr)
    return result


def rate_limit_announcement_text(row: dict, deadline: float, at: datetime) -> str:
    """Compose a concise harness/account message with known reset timing.

    Parameters: row - lifecycle identity;
        deadline - reset epoch or zero when unknown; at - reference UTC instant.
    Returns: complete spoken rate-limit message.
    """
    print(f"row=<session> deadline={deadline} at={at}", file=sys.stderr)
    kind = str(row.get("kind") or "")
    names = {"codex": "Codex", "claude": "Claude", "grok": "Grok", "openrouter": "OpenRouter",
             "nvidia": "NVIDIA", "qwen": "Local", "opencode": "OpenCode", "antigravity": "Antigravity", "cline": "Cline", "api": "API"}
    instance = rate_limit_instance_key(row).rsplit(":", 1)[1]
    result = f"{names.get(kind, kind)} instance {instance} rate limited."
    remaining = max(0, deadline - at.timestamp()) if deadline else 0
    if remaining:
        minutes = max(1, math.ceil(remaining / 60))
        days, minutes = divmod(minutes, 1440)
        hours, minutes = divmod(minutes, 60)
        parts = [f"{value} {unit}{'s' if value != 1 else ''}" for value, unit in
                 ((days, "day"), (hours, "hour"), (minutes, "minute")) if value]
        clock = datetime.fromtimestamp(deadline).strftime("%H:%M")
        result += f" Reset in {' and '.join(parts)} at {clock}."
    print("result=<alert>", file=sys.stderr)
    return result


def rate_limit_clock_speech(deadline: float) -> str:
    """Express a local 24-hour reset time clearly for the speech engine.

    Parameters: deadline - reset instant as epoch seconds.
    Returns: naturally spoken 24-hour clock wording.
    """
    print(f"deadline={deadline}", file=sys.stderr)
    local = datetime.fromtimestamp(deadline)
    hour, minute = local.hour, local.minute
    if hour == 0 and minute == 0:
        result = "midnight"
    elif minute == 0 and hour <= 12:
        result = "noon" if hour == 12 else f"{hour} o'clock"
    elif minute == 0:
        result = f"{hour} hundred"
    elif minute < 10:
        result = f"{hour} oh {minute}"
    else:
        result = f"{hour} {minute}"
    print(result, file=sys.stderr)
    return result


def rate_limit_speech_text(message: str, deadline: float, at: datetime) -> str:
    """Convert the logged reset clock to speech-friendly wording.

    Parameters: message - alert containing a digital clock if timed; deadline - reset epoch or zero; at - reference UTC instant.
    Returns: spoken rate-limit alert.
    """
    print(f"message=<alert> deadline={deadline} at={at}", file=sys.stderr)
    result = message
    if deadline and deadline > at.timestamp():
        digital_clock = datetime.fromtimestamp(deadline).strftime("%H:%M")
        result = message.removesuffix(f"at {digital_clock}.") + f"at {rate_limit_clock_speech(deadline)}."
    print("result=<alert>", file=sys.stderr)
    return result


def completion_running_tokens(
    entries: list[dict[str, Any]], *, was_running: bool, previous_tokens: list[str],
) -> set[str]:
    """Find the sessions that start or sustain a completion cycle.

    Parameters: entries - current lifecycle rows; was_running - whether a cycle is armed;
        previous_tokens - session identities from the last running observation.
    Returns: active work identities and turns held by model capacity or a pending answer.
    """
    print(f"entries={entries} was_running={was_running} previous_tokens={previous_tokens}", file=sys.stderr)
    inferred_reasons = {REASON_RECENT_PANE_ACTIVITY, "empty-prompt-grace", "inactive-shell-grace"}
    # STOPPED/INTERRUPTED are deliberate endings and a RATE wait is announced
    # through the combined rate path, so an in-flight turn flag does not
    # sustain a cycle in those phases.
    terminal_phases = {PHASE_STOPPED, PHASE_INTERRUPTED, "RATE"}
    running = set()
    for row in entries:
        token = row.get("run_token") or row.get("key") or row.get("tmux_name") or ""
        phase = row.get("phase")
        reason = row.get("phase_reason")
        if row.get("model_at_capacity") is True:
            running.add(token)
        elif row.get("active_turn") and phase not in terminal_phases:
            # A hook-confirmed in-flight turn is direct evidence for every
            # harness, including Vibe: its pane can briefly show a completion
            # footer while the turn is still active, and its goal flag stays
            # set after that prompt completes.
            running.add(token)
        elif phase == PHASE_RUNNING and (
            reason not in inferred_reasons
            or (was_running and token in previous_tokens)
        ):
            running.add(token)
        elif reason == AWAITING_USER_ANSWER and was_running and token in previous_tokens:
            # A parked question can outlive a turn and reappear during restore
            # or redraw. It extends an observed turn but cannot start one.
            running.add(token)
        elif was_running and phase == PHASE_DONE and row.get("goal_active") and row.get("kind") != "vibe":
            # Native goals can resume between turns. Vibe's goal flag comes
            # from its last prompt and stays set after that prompt completes.
            running.add(token)
    print(running, file=sys.stderr)
    return running


def claim_all_agents_finished(
    snapshot: dict[str, Any],
    *,
    state_dir: Path | None = None,
    awaiting_hooks: dict[str, str] | None = None,
    completed_hook: tuple[str, str] | None = None,
) -> bool | str | dict | None:
    """Claim the end of an observed work cycle once, allowing time for a native end hook.

    Thin wrapper delegating to _claim_all_agents_finished_impl.
    Parameters: snapshot, state_dir, awaiting_hooks, completed_hook.
    Returns: the _claim_all_agents_finished_impl result.
    """
    print(f"snapshot={snapshot}, state_dir={state_dir}, awaiting_hooks={awaiting_hooks}, completed_hook={completed_hook}", file=sys.stderr)
    _result = _claim_all_agents_finished_impl(snapshot, state_dir=state_dir, awaiting_hooks=awaiting_hooks, completed_hook=completed_hook)
    print(_result, file=sys.stderr)
    return _result

def _claim_all_agents_finished_impl(
    snapshot: dict[str, Any],
    *,
    state_dir: Path | None = None,
    awaiting_hooks: dict[str, str] | None = None,
    completed_hook: tuple[str, str] | None = None,
) -> bool | str | dict | None:
    """Claim the end of an observed work cycle once, allowing time for a native end hook.

    Parameters: snapshot - timestamped lifecycle rows; state_dir - isolated tracker directory; awaiting_hooks - voiced turns awaiting end hooks; completed_hook - token and start time of the delivered end hook.
    Returns: True for a generic claim, a rate-limited row or timed-out hook token for a combined claim, False without a claim, or None when this hook was already covered.
    """
    print(f"snapshot={snapshot} state_dir={state_dir} awaiting_hooks={awaiting_hooks} completed_hook={completed_hook}", file=sys.stderr)
    base = state_dir or default_state_dir()
    base.mkdir(parents=True, exist_ok=True)
    stamp = parse_iso_timestamp(snapshot.get("updated_at")) or datetime.now(timezone.utc)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    path = base / "all-finished-transition.json"
    result = False
    with (base / "all-finished-transition.lock").open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            previous = json.loads(path.read_text())
        except (OSError, ValueError):
            previous = {}
        if previous.get("boot_id") != boot:
            previous = {}
        prior_stamp = parse_iso_timestamp(previous.get("updated_at"))
        covered = previous.get("covered_hooks", {})
        already_covered = completed_hook is not None and covered.get(completed_hook[0]) == completed_hook[1]
        if already_covered:
            result = None
        elif prior_stamp is None or stamp > prior_stamp:
            was_running = bool(previous.get("running"))
            previous_tokens = previous.get("running_tokens", [])
            running = completion_running_tokens(
                snapshot.get("entries", []), was_running=was_running, previous_tokens=previous_tokens,
            )
            result = was_running and not running
            record = {"updated_at": stamp.isoformat(), "running": bool(running),
                      "running_tokens": sorted(running) if running else previous_tokens,
                      "boot_id": boot}
            combined_rates = previous.get("combined_rates", {})
            rate_row = next(
                (row for row in snapshot.get("entries", [])
                 if row.get("phase") == "RATE" and row.get("rate_speech_deadline") is not None
                 and (row.get("run_token") or row.get("key") or row.get("tmux_name")) in record["running_tokens"]),
                None,
            )
            pending = next(
                ((token, started_at) for token, started_at in (awaiting_hooks or {}).items()
                 if covered.get(token) != started_at),
                None,
            )
            if result and rate_row and not completed_hook:
                key = rate_limit_instance_key(rate_row)
                token = rate_row.get("run_token")
                if token and "turn_started_at" in rate_row:
                    covered[token] = rate_row["turn_started_at"]
                combined_rates[key] = {
                    "announced_at": stamp.isoformat(), "reset_at": rate_row["rate_speech_deadline"],
                    "sessions": [rate_row["tmux_name"]] if rate_row.get("tmux_name") else [],
                }
                result = rate_row
            elif result and pending:
                waiting_since = parse_iso_timestamp(previous.get("waiting_since")) or stamp
                if stamp - waiting_since < timedelta(seconds=10):
                    result = False
                    record.update(running=True, waiting_since=waiting_since.isoformat())
                else:
                    token, started_at = pending
                    covered[token] = started_at
                    result = token
            if combined_rates:
                record["combined_rates"] = combined_rates
            if covered:
                record["covered_hooks"] = covered
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(record))
            temporary.replace(path)
    print(result, file=sys.stderr)
    return result


def hook_running_snapshot(state: dict[str, Any], *, state_dir: Path | None = None) -> dict[str, Any]:
    """Overlay synchronous hook state on the latest shared lifecycle view.

    Parameters: state - locked tracker state after a hook; state_dir - tracker directory.
    Returns: timestamped running rows, preserving untracked sessions, blocked statuses and current goal deferrals.
    """
    print(f"state={object.__repr__(state)} state_dir={state_dir}", file=sys.stderr)
    snapshot = read_status_snapshot(snapshot_path(state_dir or default_state_dir()))
    observed_at = parse_iso_timestamp(snapshot.get("updated_at"))
    boot_at = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
    if observed_at is not None and observed_at.timestamp() < boot_at:
        # The first wrapper can register before the new monitor publishes.
        snapshot = {}
        observed_at = None
    agents = state.get("agents", {})
    rows = [dict(row) for row in snapshot.get("entries", []) if row.get("run_token") not in agents]
    published = {row.get("run_token"): row for row in snapshot.get("entries", []) if row.get("run_token")}
    for token, agent in agents.items():
        row = published.get(token) or {}
        started = parse_iso_timestamp(agent.get("active_started_at"))
        ended = parse_iso_timestamp(agent.get("active_completed_at"))
        # A new prompt overrides an older blocked/idle snapshot. For the same
        # turn, preserve the publisher's blocked presentation.
        newer_turn = started is not None and (observed_at is None or started > observed_at)
        newer_end = ended is not None and (observed_at is None or ended > observed_at)
        running = bool(agent.get("active_turn")) and (not row or newer_turn or row.get("phase") == PHASE_RUNNING)
        goal_active = bool(agent.get("goal_completion_deferred"))
        checked_at = parse_iso_timestamp(agent.get("goal_completion_checked_at"))
        # A newer native observation may see a paused/deleted goal even when
        # no further Stop hook arrives. Do not keep an old hook deferral alive.
        if row and observed_at is not None and checked_at is not None and observed_at > checked_at:
            goal_active = bool(row.get("goal_active"))
        stopped_by_limit = started is not None and agent.get("rate_limited_turn_at") == agent.get("active_started_at")
        if (row.get("kind") == "vibe" and not newer_turn and not newer_end
                and (row.get("phase_reason") == AWAITING_USER_ANSWER
                     or (row.get("phase") == PHASE_RUNNING and row.get("phase_reason") == "in-flight-footer"))):
            # A native Vibe replay can run before ACC observes its start.
            # The live spinner or question is evidence even on an idle hook record.
            rows.append(row)
        elif row.get("model_at_capacity") is True and not newer_turn and not newer_end:
            rows.append(row)
        elif not newer_turn and ((row.get("phase") == "RATE" and row.get("model_at_capacity") is not True) or (
                agent.get("active_turn") and row.get("phase_reason") == AWAITING_USER_ANSWER)):
            rows.append(row)
        elif not running and stopped_by_limit:
            rows.append({**row, "run_token": token, "phase": "RATE", "kind": agent.get("kind"),
                         "codex_instance": agent.get("codex_instance"), "turn_started_at": agent["active_started_at"],
                         "rate_speech_deadline": agent["rate_limited_turn_deadline"]})
        else:
            rows.append({"run_token": token, "phase": PHASE_RUNNING if running else PHASE_DONE,
                         "kind": agent.get("kind") or row.get("kind"),
                         "active_turn": bool(agent.get("active_turn")),
                         "phase_reason": "" if newer_turn or row.get("phase_reason") == AWAITING_USER_ANSWER
                         else row.get("phase_reason", ""),
                         "ready_completed_at": "" if newer_turn else row.get("ready_completed_at", ""),
                         "goal_active": goal_active})
    result = {"updated_at": datetime.now(timezone.utc).isoformat(), "entries": rows}
    print(result, file=sys.stderr)
    return result


def all_agents_finished_message(completion_message: str) -> str:
    """Build one announcement from optional final-agent completion text.

    Parameters: completion_message - final agent's spoken completion text.
    Returns: punctuated text for a single announcement.
    """
    print(f"completion_message={completion_message}", file=sys.stderr)
    text = completion_message.strip()
    result = f"All agents finished with {text}" if text else "All agents finished"
    if not result.endswith((".", "!", "?")):
        result += "."
    print(result, file=sys.stderr)
    return result


def announce_finished_transition(
    state: dict[str, Any],
    snapshot: dict[str, Any],
    state_dir: Path,
    completion_text: Callable[[dict[str, Any]], str] | None = None,
    *,
    guard_tracker_write: bool = False,
) -> bool:
    """Queue a running-to-zero announcement from a lifecycle observer.

    Parameters: state - tracker's lifecycle state; snapshot - current phases;
        state_dir - tracker directory; completion_text - optional final-agent wording resolver;
        guard_tracker_write - defer the claim while a tracker transaction is open.
    Returns: True after observing the transition, or False if the tracker is writing.
    """
    print(f"state={object.__repr__(state)} snapshot={object.__repr__(snapshot)} state_dir={state_dir} completion_text={completion_text} guard_tracker_write={guard_tracker_write}", file=sys.stderr)
    awaiting_hooks = awaiting_finish_hooks(state, snapshot)
    with ((state_dir / "state.lock").open("a+") if guard_tracker_write else nullcontext()) as tracker_lock:
        if tracker_lock is not None:
            try:
                # The scanner can arm the speech ledger before saving the
                # active turn. Let the writer or a later poll observe saved
                # state while display updates continue.
                fcntl.flock(tracker_lock.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                print(False, file=sys.stderr)
                return False
        claim = claim_all_agents_finished(
            snapshot, state_dir=state_dir, awaiting_hooks=awaiting_hooks,
        )
    if isinstance(claim, dict):
        agent = state.get("agents", {}).get(claim.get("run_token")) or {}
        at = parse_iso_timestamp(snapshot["updated_at"])
        deadline = claim["rate_speech_deadline"]
        message = rate_limit_announcement_text(claim, deadline, at)
        announce_zero_running_agents(state_dir, rate_limit_speech_text(message, deadline, at),
                                     agent.get("voice", ""), rate_limited=True)
    elif isinstance(claim, str):
        agent = state.get("agents", {}).get(claim) or state["retired_end_hook_agents"][claim]
        message = completion_text(agent) if completion_text else agent.get("completion_message", "")
        announce_zero_running_agents(state_dir, message, agent.get("voice", ""))
    elif claim:
        announce_zero_running_agents(state_dir)
    print(True, file=sys.stderr)
    return True


def announce_zero_running_agents(state_dir: Path, completion_message: str = "", voice: str = "", *, rate_limited: bool = False) -> None:
    """Queue the global completion sentence without delaying lifecycle polling.

    Parameters: state_dir - tracker directory owning mute, speed and volume controls; completion_message - optional last-agent text; voice - optional final agent voice; rate_limited - speak a rate notice after the finish prefix.
    Returns: None.
    """
    print(f"state_dir={state_dir} completion_message={completion_message} voice={voice} rate_limited={rate_limited}", file=sys.stderr)
    message = (f"All agents finished. {completion_message}" if rate_limited
               else all_agents_finished_message(completion_message))
    local = Path.home() / ".local/bin/agent-tts"
    engine = str(local) if local.is_file() else shutil.which("agent-tts")
    if engine:
        environment = dict(os.environ)
        environment["ACC_TRACKER_STATE_DIR"] = str(state_dir)
        environment["ATTS_STATE_DIR"] = os.environ.get("ATTS_STATE_DIR") or str(state_dir)
        environment["ATTS_ANNOUNCE_WORKSPACE"] = "0"
        # Observer claims carry no native turn identity. Keep the engine's
        # replay guard even when the launching process inherited a bypass.
        environment.pop("ATTS_PLAYBACK_ALREADY_DEDUPED", None)
        try:
            subprocess.Popen(
                [engine, "announce", "--event", "finish", "--completion-message", message,
                 "--voice", voice or os.environ.get("CODEX_TTS_VOICE") or os.environ.get("CODEX__TTS_VOICE") or "af_aoede"],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            pass  # An unavailable engine never prevents lifecycle publication.
    print(None, file=sys.stderr)


def announce_terminal_question(registry_entry: dict[str, Any], state_dir: Path) -> None:
    """Queue shared clarification speech with the asking terminal as its context.

    Parameters: registry_entry - asking session's metadata; state_dir - tracker
        state used by the speech engine for shared audio settings.
    Returns: None after queuing speech or when the engine is unavailable.
    """
    print(f"registry_entry={object.__repr__(registry_entry)} state_dir={state_dir}", file=sys.stderr)
    local = Path.home() / ".local/bin/agent-tts"
    engine = str(local) if local.is_file() else shutil.which("agent-tts")
    if engine:
        environment = dict(os.environ)
        environment["ACC_TRACKER_STATE_DIR"] = str(state_dir)
        environment["ATTS_STATE_DIR"] = os.environ.get("ATTS_STATE_DIR") or str(state_dir)
        environment.pop("WINDOWID", None)
        environment.pop("TMUX_PANE", None)
        environment["TMUX"] = environment.get("TMUX") or "tracked"
        name = str(registry_entry.get("tmux_name") or "")
        try:
            result = subprocess.run(
                ["tmux", "display-message", "-p", "-t", f"={name}:", "#{pane_id}"],
                capture_output=True, text=True, check=False, timeout=1,
            )
            pane = result.stdout.strip()
            if result.returncode == 0 and re.fullmatch(r"%\d+", pane):
                environment["TMUX_PANE"] = pane
        except (OSError, subprocess.TimeoutExpired):
            pass  # The engine can still speak with an unknown workspace.
        launch_env = registry_entry.get("launch_env") or {}
        voice = (str(launch_env.get("CLAUDE_CLARIFY_VOICE") or "").strip()
                 or os.environ.get("CLAUDE_CLARIFY_VOICE", "").strip() or "af_jessica")
        project = str(registry_entry.get("project_name") or "")
        path = str(registry_entry.get("project_path") or "")
        if registry_entry.get("kind") == "claude":
            # Claude's own hook asks seconds later and names the folder. Matching its
            # words lets the engine drop that repeat.
            project = Path(path).name or project
        try:
            subprocess.Popen(
                [engine, "clarify", "--voice", voice,
                 "--project-name", project, "--project-path", path],
                env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            pass
    print(None, file=sys.stderr)


def announce_new_questions(registry_rows, previous_questions, quiet, pane_store, snapshot, base):
    """Speak once when a supported terminal starts waiting for an answer.

    Parameters: registry_rows - tracked sessions; previous_questions - already waiting names;
        quiet - muted names; pane_store - current waits; snapshot - published rows; base - tracker state path.
    Returns: None.
    """
    print(f"registry_rows={object.__repr__(registry_rows)} previous_questions={previous_questions} quiet={quiet} "
          f"pane_store={object.__repr__(pane_store)} snapshot={object.__repr__(snapshot)} base={base}", file=sys.stderr)
    for session in registry_rows:
        name = session.get("tmux_name")
        row = snapshot["by_tmux"].get(name, {})
        # Between turns, Claude's dialogs are menus the user opened, such as /model.
        if session.get("kind") == "claude" and not row.get("active_turn"):
            continue
        if (session.get("kind") in {"claude", "vibe", "antigravity"}
                and name not in previous_questions and name not in quiet
                and pane_store.get(name, {}).get("awaiting_user_answer")
                and row.get("phase_reason") == AWAITING_USER_ANSWER):
            announce_terminal_question(session, base)
    print(None, file=sys.stderr)
