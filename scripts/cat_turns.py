"""codex-agent-tracker — agent turn completion, workflow finish and stale cleanup.
"""
import sys
import hashlib
import json
import re
from pathlib import Path




def finish_agent_workflow(agent: dict, completed_at: str, outcome: str = 'Complete') -> bool:
    """Route a validated native or hook end to its registered UI owner.

    Parameters: agent - tracked launcher; completed_at - actual end timestamp;
        outcome - Complete or Interrupted.
    Returns: whether the owning workflow checkpoint advanced.
    """
    print(f'agent={object.__repr__(agent)} completed_at={completed_at} outcome={outcome}')
    timestamp = parse_time(completed_at)
    if timestamp is None or not agent.get('feature_key'):
        print(False)
        return False
    for row in list_sessions():
        env = row.get('launch_env') or {}
        if isinstance(env, dict) and env.get('ACC_FEATURE_KEY') == agent['feature_key']:
            result = finish_registered_workflow(row, timestamp.timestamp(), STATE_DIR, outcome, live_end=True)
            print(result)
            return result
    print(False)
    return False

def refresh_agent_window_title(state: dict, path: Path, context: dict) -> None:
    """Re-assert the Kitty title after a session's cwd changes.

    Codex-style agents create their linked worktree *after* launch, so the
    launch-time title has no worktree segment to show. ``turn_context`` events
    record the session's live cwd; when it moves (e.g. into a worktree), the
    title is rebuilt so the trailing segment shows the actual worktree-root
    basename instead of repeating the project name.
    """
    if session_kind(path) != "codex":
        return
    cwd = context.get("cwd") or ""
    agent = best_agent_for_session(state, path, cwd)
    if not agent.get("token"):
        return
    prompt = agent.get("task_description", "") or ""
    kitty_window_id = agent.get("kitty_window_id", "")
    terminal_device = agent.get("terminal_device", "")
    if not prompt or not (kitty_window_id or terminal_device):
        return
    project_path = agent.get("project_path") or agent.get("cwd", "")
    title = build_window_title(prompt, project_path, worktree_path=cwd)
    append_log(f"title refresh cwd={cwd} title={title}")
    set_terminal_prompt_title(
        title,
        kitty_window_id=kitty_window_id,
        terminal_device=terminal_device,
    )


def restart_agent_workflow(agent: dict, submitted_at: float, prompt: str = "", deduplicate: bool = False,
                           continuation: bool = False, turn_id: str = '', new_plan: bool = False,
                           steering: bool = False, mode: str = '', retain_plan: bool = False) -> bool:
    """Invalidate stale progress for the registered session owning a prompt.

    Parameters: agent - tracked launcher identity; submitted_at - actual submission epoch;
        prompt - submitted text; deduplicate - ignore repeated hooks without native turn IDs;
        continuation - preserve plan freshness for an automatic goal turn; turn_id - native identity;
        new_plan - whether a new user turn owns a fresh Markdown file;
        steering - whether the accepted text applies to active work;
        mode - an already classified native prompt mode;
        retain_plan - keep the saved plan for a promptless lifecycle turn.
    Returns: True when this session's prompt checkpoint advanced, otherwise False.
    """
    print(f"agent={agent} submitted_at={submitted_at} prompt={prompt} deduplicate={deduplicate} continuation={continuation} turn_id={turn_id} new_plan={new_plan} steering={steering} mode={mode} retain_plan={retain_plan}")
    signature = hashlib.sha256(prompt.encode()).hexdigest()
    if deduplicate and agent.get("workflow_prompt_signature") == signature:
        print(False)
        return False
    feature_key = agent.get("feature_key")
    if not feature_key:
        print(False)
        return False
    for row in list_sessions():
        env = row.get("launch_env") or {}
        if not isinstance(env, dict) or env.get("ACC_FEATURE_KEY") != feature_key:
            continue
        activity = mode or (workflow_prompt_mode(prompt) if prompt else '')
        result = restart_registered_workflow(row, submitted_at, STATE_DIR, continuation, activity,
                                             turn_id, new_plan=new_plan, steering=steering, prompt=prompt,
                                             retain_plan=retain_plan)
        if result and prompt:
            agent["workflow_prompt_signature"] = signature
        print(result)
        return result
    print(False)
    return False


def process_session_line(state: dict, path: Path, line: str) -> bool:
    """Process one JSONL session event through its owning lifecycle helpers.

    Parameters: state - mutable tracker state; path - owning rollout; line - raw JSON event.
    Returns: True when a prompt-start announcement was handled, otherwise False.
    """
    print(f"state={object.__repr__(state)}, path={path}, line=<redacted event>", file=sys.stderr)
    _result = _process_session_line_impl(state, path, line)
    print(_result, file=sys.stderr)
    return _result

def _process_session_line_impl(state: dict, path: Path, line: str) -> bool:
    """Process one JSONL session event through its owning lifecycle helpers.

    Parameters: state - mutable tracker state; path - owning rollout; line - raw JSON event.
    Returns: True when a prompt-start announcement was handled, otherwise False.
    """
    print(f"state={object.__repr__(state)} path={path} line=<redacted event>")
    try:
        item = json.loads(line)
    except Exception:
        print(False)
        return False
    payload = item.get("payload")
    if not isinstance(payload, dict):
        print(False)
        return False

    path_key = str(path)
    context_by_path = state.setdefault("session_context", {})
    context = context_by_path.setdefault(path_key, {})

    turn_id = context.get('turn_id', '')
    native_prompt = parse_native_workflow_prompt(item, turn_id)
    if native_prompt:
        closed_turn = bool(turn_id and context.get('last_completed_turn_id') == turn_id)
        if closed_turn and item.get('type') == 'response_item':
            print(False)
            return False
        agent = best_agent_for_session(state, path, context.get('cwd'))
        context['workflow_mode'] = native_prompt[0]
        if agent.get('token'):
            active = not closed_turn and bool(turn_id or agent.get('active_turn'))
            restart_agent_workflow(agent, native_prompt[1], native_prompt[2], turn_id=turn_id if active else '',
                                   new_plan=not active, steering=active, mode=native_prompt[0])
        if item.get('type') == 'response_item':
            print(False)
            return False

    if item.get("type") == "session_meta":
        context["session_id"] = payload.get("id") or ""
        context["cwd"] = payload.get("cwd") or context.get("cwd", "")
        print(False)
        return False

    if item.get("type") == "turn_context":
        previous_cwd = context.get("cwd", "")
        context["cwd"] = payload.get("cwd") or context.get("cwd", "")
        context["turn_id"] = payload.get("turn_id") or context.get("turn_id", "")
        context["turn_context_turn_id"] = context["turn_id"]
        if context["cwd"] and context["cwd"] != previous_cwd:
            refresh_agent_window_title(state, path, context)
        if context.pop("pending_task_started", False):
            announce_prompt_started(state, path, context)
            print(True)
            return True
        print(False)
        return False

    if not isinstance(payload, dict):
        print(False)
        return False

    payload_type = payload.get("type")
    if payload_type == "thread_goal_updated":
        goal = parse_native_goal_creation(item)
        if goal is not None:
            goal_at, objective = goal
            agent = best_agent_for_session(state, path, context.get("cwd"))
            if agent.get("active_turn") and agent.get("token"):
                restart_agent_workflow(agent, goal_at, objective, turn_id=turn_id, steering=True)
            else:
                context["workflow_new_goal"] = True
        print(False)
        return False

    if payload_type == "token_count":
        kind = session_kind(path)
        if kind in {"openrouter", "nvidia"}:
            print(False)
            return False
        info = payload.get("info") or {}
        state.setdefault("usage", {})[kind] = {
            "updated_at": now(),
            "total_token_usage": info.get("total_token_usage", {}),
            "last_token_usage": info.get("last_token_usage", {}),
            "model_context_window": info.get("model_context_window"),
            "rate_limits": payload.get("rate_limits", {}),
        }
        print(False)
        return False

    if payload_type == "task_started":
        context["task_started_at"] = item.get("timestamp", "")
        context["turn_id"] = payload.get("turn_id") or context.get("turn_id", "")
        new_goal = context.pop("workflow_new_goal", False)
        context["workflow_continuation"] = native_workflow_continuation(payload) and not new_goal
        context['workflow_mode'] = 'continue' if context['workflow_continuation'] else 'task'
        agent = best_agent_for_session(state, path, context.get("cwd"))
        native_id = re.search(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl$", path.name)
        if (not agent.get("token") and native_id and context.get("session_id") == native_id.group(1)
                and bind_native_turn_to_launch(state, path, native_id.group(1))):
            agent = best_agent_for_session(state, path, context.get("cwd"))
        started = parse_time(context["task_started_at"])
        if agent.get("token") and started is not None:
            restart_agent_workflow(agent, started.timestamp(),
                                   continuation=context["workflow_continuation"], turn_id=context['turn_id'],
                                   new_plan=not context["workflow_continuation"])
        context["pending_task_started"] = True
        # Native task_started precedes turn_context, sometimes by minutes
        # while the first response waits. Registry identity already proves
        # ownership without cwd; start its clock before pane heuristics can
        # mistake the previous turn's footer for the new turn's completion.
        if (context.get("session_id") or native_id) and agent.get("token"):
            context["pending_task_started"] = False
            announce_prompt_started(state, path, context)
            print(True)
            return True
        if context.get("cwd") and context.get("turn_context_turn_id") == context.get("turn_id"):
            context["pending_task_started"] = False
            announce_prompt_started(state, path, context)
            print(True)
            return True
        print(False)
        return False

    if payload_type in {"task_complete", "turn_aborted"}:
        if payload.get("turn_id") and context.get("turn_id") and payload["turn_id"] != context["turn_id"]:
            append_log(f"stale session end ignored path={path} turn_id={payload['turn_id']}")
            print(False)
            return False
        if payload.get("turn_id") and payload.get("turn_id") == context.get("last_completed_turn_id"):
            print(False)
            return False
        context["last_completed_turn_id"] = payload.get("turn_id") or context.get("turn_id", "")
        context['task_completed_at'] = item.get('timestamp') or now()
        context['workflow_outcome'] = 'Interrupted' if payload_type == 'turn_aborted' else 'Complete'
        complete_agent_turn_from_session(state, path, context)
        update_all_finished_announcement(state)
        print(False)
        return False

    if payload_type == "user_message":
        last_timestamp = context.get("last_user_message_timestamp")
        timestamp = item.get("timestamp", "")
        if timestamp and timestamp == last_timestamp:
            print(False)
            return False
        context["last_user_message_timestamp"] = timestamp
        message = payload.get("message") or ""
        agent = best_agent_for_session(state, path, context.get("cwd"))
        maybe_mark_phrase_automation_note_done(agent, message, log=append_log)
        agent["task_description"] = normalize_task_description(message)
        kitty_window_id = agent.get("kitty_window_id", "")
        terminal_device = agent.get("terminal_device", "")
        if session_kind(path) == "codex" and message and (kitty_window_id or terminal_device):
            project_path = agent.get("project_path") or agent.get("cwd", "")
            set_terminal_prompt_title(
                build_window_title(
                    message,
                    project_path,
                    worktree_path=context.get("cwd") or agent.get("cwd", ""),
                ),
                kitty_window_id=kitty_window_id,
                terminal_device=terminal_device,
            )
        print(False)
        return False

    print(False)
    return False


def recover_registered_session_turns(state: dict, files: list[Path]) -> None:
    """Recover exact live conversations once per launcher token, without replay.

    Parameters: state - mutable tracker state; files - available rollout paths.
    Returns: None.
    """
    print(f"state={object.__repr__(state)}, files={object.__repr__(files)}", file=sys.stderr)
    _result = _recover_registered_session_turns_impl(state, files)
    print(_result, file=sys.stderr)
    return _result

def _recover_registered_session_turns_impl(state: dict, files: list[Path]) -> None:
    """Recover exact live conversations once per launcher token, without replay.

    Registry thread ids and account homes identify the rollout; cwd alone is
    ambiguous when several agents share a project. Only lifecycle records are
    read during recovery, so old prompts, titles, queue work, and speech are
    never replayed. Vibe uses its native reboot receipt and current projection.

    Parameters: state - mutable tracker state; files - available rollout paths.
    Returns: None.
    """
    print(f"state={object.__repr__(state)} files={files}")
    agents = tracked_agents(state)
    contexts = state.setdefault("session_context", {})
    bindings = state.setdefault("session_agent_tokens", {})
    offsets = state.setdefault("session_offsets", {})
    for row in list_sessions():
        runtime_id = row.get("runtime_session_id") or ""
        env = row.get("launch_env") or {}
        feature_key = env.get("ACC_FEATURE_KEY") or ""
        home = env.get("CODEX_HOME") or ""
        if not runtime_id or not feature_key or not home:
            continue
        candidates = [a for a in agents if a.get("feature_key") == feature_key
                      and a.get("kind") == row.get("kind")]
        if not candidates:
            continue
        agent = next((a for a in candidates if not a.get("discovered")), candidates[-1])
        if row.get("kind") == "vibe":
            # Vibe can publish its recovery receipt after session_start has
            # returned. The live wrapper can still adopt that exact turn.
            transcript = row.get("vibe_transcript_path")
            if transcript and not agent.get("active_started_at"):
                turn_id = recover_vibe_resumed_turn(row, runtime_id, Path(transcript), STATE_DIR)
                if turn_id:
                    mark_agent_turn_started(state, agent, Path(transcript), {"turn_id": turn_id})
                    append_log(f"Vibe resumed turn recovered token={agent['token']} turn_id={turn_id}")
            continue
        root = Path(home).expanduser() / "sessions"
        for path in files:
            # Compare names first: this runs under the state lock for every rollout and session.
            if not path.name.endswith(f"{runtime_id}.jsonl") or not path.is_relative_to(root):
                continue
            key = str(path)
            context = contexts.setdefault(key, {})
            if (context.get("lifecycle_agent_token") == agent.get("token")
                    and context.get("lifecycle_binding_version") == 6):
                continue
            latest_start = None
            latest_end = None
            latest_outcome = "Complete"
            latest_mode = ''
            plan_requested_ns = 0
            latest_prompt_at = 0.0
            latest_prompt_text = ''
            new_goal = False
            cwd = ""
            try:
                with path.open(encoding="utf-8") as stream:
                    for line in stream:
                        try:
                            item = json.loads(line)
                        except ValueError:
                            continue
                        payload = item.get("payload") or {}
                        if not isinstance(payload, dict):
                            continue
                        if item.get("type") in {"session_meta", "turn_context"}:
                            cwd = payload.get("cwd") or cwd
                        prompt = parse_native_workflow_prompt(item, latest_start[0] if latest_start else '')
                        if prompt and latest_start and latest_end is None:
                            latest_mode, latest_prompt_at, latest_prompt_text = prompt
                        if item.get("type") != "event_msg":
                            continue
                        if payload.get("type") == "thread_goal_updated":
                            goal = parse_native_goal_creation(item)
                            if goal is not None:
                                if latest_start and latest_end is None:
                                    latest_mode = 'task'
                                    latest_prompt_at, latest_prompt_text = goal
                                else:
                                    new_goal = True
                        if payload.get("type") == "task_started":
                            latest_start = (payload.get("turn_id") or "", item.get("timestamp", ""),
                                            native_workflow_continuation(payload) and not new_goal)
                            new_goal = False
                            latest_mode = 'continue' if latest_start[2] else 'task'
                            latest_prompt_at = 0.0
                            latest_prompt_text = ''
                            if latest_mode == 'task':
                                started_at = parse_time(latest_start[1])
                                if started_at:
                                    plan_requested_ns = int(started_at.timestamp() * 1_000_000_000)
                            latest_end = None
                        elif payload.get("type") in {"task_complete", "turn_aborted"}:
                            if latest_start and payload.get("turn_id") in {None, "", latest_start[0]}:
                                latest_end = item.get("timestamp", "")
                                latest_outcome = "Interrupted" if payload.get("type") == "turn_aborted" else "Complete"
                    offset = stream.tell()
            except OSError as exc:
                append_log(f"session lifecycle recovery failed path={path}: {exc}")
                continue
            bindings[key] = agent.get("token", "")
            context.update({"session_id": runtime_id, "cwd": cwd,
                            "lifecycle_agent_token": agent.get("token", ""),
                            "lifecycle_binding_version": 6})
            if latest_start:
                started = parse_time(latest_start[1])
                registered = parse_time(agent.get("started_at"))
                if (latest_end is None and started and registered
                        and (registered - started).total_seconds() > 3
                        and agent.get("active_turn_id") != latest_start[0]):
                    # A newly restored terminal may replay a turn interrupted
                    # before its wrapper existed. That is historical work,
                    # not proof that the reopened CLI resumed execution.
                    append_log(f"historical open turn ignored token={agent.get('token', '')} "
                               f"turn_id={latest_start[0]}")
                    offsets[key] = offset
                    continue
                context.update({"turn_id": latest_start[0], "task_started_at": latest_start[1],
                                "turn_context_turn_id": latest_start[0],
                                "workflow_continuation": latest_start[2], 'workflow_mode': latest_mode})
                if started:
                    if latest_end is None and not latest_start[2] and latest_prompt_at:
                        restart_registered_workflow(row, started.timestamp(), STATE_DIR,
                            turn_id=latest_start[0], new_plan=True)
                    restart_registered_workflow(row, max(started.timestamp(), latest_prompt_at), STATE_DIR,
                        mode=latest_mode, turn_id=latest_start[0], recovered_plan_ns=plan_requested_ns,
                        new_plan=latest_end is None and not latest_start[2] and not latest_prompt_at,
                        steering=bool(latest_prompt_at), prompt=latest_prompt_text if latest_end is None else '')
                if latest_end is None:
                    # Version 2 could synthesize an end from quota polling
                    # while this exact native turn remained open. Re-read it
                    # once on upgrade and discard that synthetic end.
                    agent.pop("active_completed_at", None)
                    mark_agent_turn_started(state, agent, path, context)
                else:
                    context["last_completed_turn_id"] = latest_start[0]
                    context["task_completed_at"] = latest_end
                    context["workflow_outcome"] = latest_outcome
                    agent["active_turn"] = False
                    agent["active_turn_id"] = ""
                    started = parse_time(latest_start[1])
                    ended = parse_time(latest_end)
                    if started:
                        agent["active_started_at"] = started.isoformat()
                    if ended:
                        agent["active_completed_at"] = ended.isoformat()
                        finish_registered_workflow(row, ended.timestamp(), STATE_DIR, latest_outcome)
                append_log(f"session lifecycle recovered token={agent.get('token', '')} "
                           f"turn_id={latest_start[0]} active={latest_end is None}")
            offsets[key] = offset
    print(None)


def watch_session_logs_once(state: dict) -> int:
    """Consume newly appended events from session logs."""
    initialize_session_watch(state)
    offsets = state.setdefault("session_offsets", {})
    announced = 0
    files = list_session_files()
    recover_registered_session_turns(state, files)
    for path in files:
        path_key = str(path)
        try:
            size = path.stat().st_size
        except Exception:
            continue
        offset = int(offsets.get(path_key, 0) or 0)
        if size < offset:
            offset = 0
        if size == offset:
            continue
        try:
            with path.open("r", encoding="utf-8") as f:
                f.seek(offset)
                for line in f:
                    if process_session_line(state, path, line):
                        announced += 1
                offsets[path_key] = f.tell()
        except Exception as exc:
            append_log(f"session watch failed {path}: {exc}")
            offsets[path_key] = size
    return announced


def clean_stale_agents(state: dict) -> list[str]:
    """Remove tracker entries for exited agents."""
    removed = []
    for token, agent in list(state.get("agents", {}).items()):
        pid = int(agent.get("pid") or 0)
        if not pid_alive(pid):
            removed.append(agent.get("label") or token)
            del state["agents"][token]
    if removed:
        append_log("stale removed: " + ", ".join(removed))
    return removed


def clean_stale_queue_items(state: dict) -> list[str]:
    """Remove stale running entries from the Local queue."""
    removed = []
    for item in state.get("qwen_queue", []):
        if item.get("status") not in {"queued", "running"}:
            continue
        owner_pid = int(item.get("owner_pid") or 0)
        if owner_pid > 0 and not pid_alive(owner_pid):
            item["status"] = "cancelled" if item.get("status") == "queued" else "failed"
            item["finished_at"] = now()
            item["stale_reason"] = "owner process exited"
            removed.append(item.get("id", "unknown"))
    if removed:
        append_log("stale queue removed: " + ", ".join(removed))
    return removed
