"""codex-agent-tracker — agent turn completion, workflow finish and stale cleanup.
"""
import sys
import hashlib
import json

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


def _start_live_turn(state, path, context, decision):
    """Bind the native launch before deciding whether to announce immediately.
    Parameters: state - tracker state; path - rollout; context - updated turn; decision - native start.
    Returns: whether the start was announced.
    """
    print("state=<tracker> path=%s context=<turn> decision=<start>" % path, file=sys.stderr)
    context.pop("workflow_new_goal", None)
    agent = best_agent_for_session(state, path, context.get("cwd"))
    if not agent.get("token") and decision["bind"] and bind_native_turn_to_launch(state, path, decision["bind"]):
        agent = best_agent_for_session(state, path, context.get("cwd"))
    started = parse_time(context["task_started_at"])
    if agent.get("token") and started is not None:
        restart_agent_workflow(agent, started.timestamp(), continuation=context["workflow_continuation"],
                               turn_id=context["turn_id"], new_plan=not context["workflow_continuation"])
    ready = decision["ready"] or bool(decision["identified"] and agent.get("token"))
    context["pending_task_started"] = not ready
    if ready:
        announce_prompt_started(state, path, context)
    print(ready, file=sys.stderr)
    return ready


def _live_prompt_title(state, path, context, message):
    """Apply a new user message to linked notes and the terminal title.
    Parameters: state - tracker state; path - rollout; context - current turn; message - user text.
    Returns: None.
    """
    print("state=<tracker> path=%s context=<turn> message=<redacted>" % path, file=sys.stderr)
    agent = best_agent_for_session(state, path, context.get("cwd"))
    maybe_mark_phrase_automation_note_done(agent, message, log=append_log)
    agent["task_description"] = normalize_task_description(message)
    window = agent.get("kitty_window_id", "")
    device = agent.get("terminal_device", "")
    if session_kind(path) == "codex" and message and (window or device):
        project = agent.get("project_path") or agent.get("cwd", "")
        title = build_window_title(message, project, worktree_path=context.get("cwd") or agent.get("cwd", ""))
        set_terminal_prompt_title(title, kitty_window_id=window, terminal_device=device)
    print(None, file=sys.stderr)


def process_session_line(state: dict, path: Path, line: str) -> bool:
    """Apply the native transition for one rollout event to the running tracker.
    Parameters: state - mutable tracker state; path - owning rollout; line - raw JSON event.
    Returns: whether a prompt-start announcement was handled.
    """
    print(f"state=<tracker> path={path} line=<redacted event>", file=sys.stderr)
    from agent_workflow_status import _native_event_time
    try:
        item = json.loads(line)
    except (ValueError, RecursionError, TypeError):
        item = None
    if not isinstance(item, dict) or not isinstance(item.get("payload"), dict):
        print(False, file=sys.stderr)
        return False

    context = state.setdefault("session_context", {}).setdefault(str(path), {})
    stamp = _native_event_time(item)
    fields = ("turn_id", "cwd", "session_id", "last_completed_turn_id", "turn_context_turn_id",
              "workflow_new_goal", "last_user_message_timestamp")
    decision = acc_native.call(None, "workflow_activity", action="live", input={
        "item": item, "filename": path.name, "epoch": int(stamp) if stamp is not None else None,
        "context": {key: context[key] for key in fields if key in context},
    })
    turn = context.get("turn_id", "")
    if decision.get("prompt"):
        mode, text = decision["prompt"]
        agent = best_agent_for_session(state, path, context.get("cwd"))
        context["workflow_mode"] = mode
        if agent.get("token"):
            active = not decision["closed"] and bool(turn or agent.get("active_turn"))
            restart_agent_workflow(agent, stamp, text, turn_id=turn if active else "",
                                   new_plan=not active, steering=active, mode=mode)

    announced = False
    context.update(decision.get("patch", {}))
    action = decision["action"]
    if action == "context":
        if decision["refresh"]:
            refresh_agent_window_title(state, path, context)
        if context.pop("pending_task_started", False):
            announce_prompt_started(state, path, context)
            announced = True
    elif action == "goal" and decision["objective"]:
        agent = best_agent_for_session(state, path, context.get("cwd"))
        if agent.get("active_turn") and agent.get("token"):
            restart_agent_workflow(agent, stamp, decision["objective"], turn_id=turn, steering=True)
        else:
            context["workflow_new_goal"] = True
    elif action == "usage":
        kind = session_kind(path)
        if kind not in {"openrouter", "nvidia"}:
            state.setdefault("usage", {})[kind] = {"updated_at": now(), **decision["usage"]}
    elif action == "start":
        announced = _start_live_turn(state, path, context, decision)
    elif action == "stale":
        append_log(f"stale session end ignored path={path} turn_id={item['payload']['turn_id']}")
    elif action == "finish":
        if not context["task_completed_at"]:
            context["task_completed_at"] = now()
        complete_agent_turn_from_session(state, path, context)
        update_all_finished_announcement(state)
    elif action == "message":
        _live_prompt_title(state, path, context, item["payload"].get("message") or "")
    print(announced, file=sys.stderr)
    return announced


def recover_registered_session_turns(state: dict, files: list[Path]) -> None:
    """Recover exact live conversations once per launcher token, without replay.

    Parameters: state - mutable tracker state; files - available rollout paths.
    Returns: None.
    """
    print(f"state={object.__repr__(state)}, files={object.__repr__(files)}", file=sys.stderr)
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
            history = acc_native.call(None, "workflow_activity", action="recover", path=key)
            if "error" in history:
                append_log(f"session lifecycle recovery failed path={path}: {history['error']}")
                continue
            bindings[key] = agent.get("token", "")
            context.update({"session_id": runtime_id, "cwd": history["cwd"],
                            "lifecycle_agent_token": agent.get("token", ""),
                            "lifecycle_binding_version": 6})
            if history["start"]:
                _apply_recovered_turn(state, agent, row, path, context, history)
            offsets[key] = history["offset"]
    print(None, file=sys.stderr)


def _apply_recovered_turn(state, agent, row, path, context, history):
    """Update the bound agent and workflow without replaying notifications.
    Parameters: state - tracker state; agent - bound process; row - registry entry;
        path - rollout; context - mutable session metadata; history - native turn summary.
    Returns: None.
    """
    print("state=<tracker> agent=<process> row=<session> path=<rollout> "
          "context=<session> history=<private summary>", file=sys.stderr)
    latest_start = history["start"]
    latest_end = history["end"]
    latest_outcome = history["outcome"]
    latest_prompt_at = history["prompt_at"]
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
        print(None, file=sys.stderr)
        return
    context.update({"turn_id": latest_start[0], "task_started_at": latest_start[1],
                    "turn_context_turn_id": latest_start[0],
                    "workflow_continuation": latest_start[2], 'workflow_mode': history["mode"]})
    if started:
        if latest_end is None and not latest_start[2] and latest_prompt_at:
            restart_registered_workflow(row, started.timestamp(), STATE_DIR,
                turn_id=latest_start[0], new_plan=True)
        restart_registered_workflow(row, max(started.timestamp(), latest_prompt_at), STATE_DIR,
            mode=history["mode"], turn_id=latest_start[0], recovered_plan_ns=history["requested_ns"],
            new_plan=latest_end is None and not latest_start[2] and not latest_prompt_at,
            steering=bool(latest_prompt_at), prompt=history["text"] if latest_end is None else '')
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
        ended = parse_time(latest_end)
        if started:
            agent["active_started_at"] = started.isoformat()
        if ended:
            agent["active_completed_at"] = ended.isoformat()
            finish_registered_workflow(row, ended.timestamp(), STATE_DIR, latest_outcome)
    append_log(f"session lifecycle recovered token={agent.get('token', '')} "
               f"turn_id={latest_start[0]} active={latest_end is None}")
    print(None, file=sys.stderr)


def watch_session_logs_once(state: dict) -> int:
    """Consume newly appended events from session logs.
    Parameters: state - mutable tracker state.
    Returns: number of announced starts.
    """
    print("state=<tracker>", file=sys.stderr)
    initialize_session_watch(state)
    offsets = state.setdefault("session_offsets", {})
    announced = 0
    files = list_session_files()
    recover_registered_session_turns(state, files)
    cursors = [(str(path), int(offsets.get(str(path)) or 0)) for path in files]
    changes = acc_native.call(None, "session_watch", action="inspect", files=cursors)
    for index, offset, size in changes:
        path = files[index]
        path_key = str(path)
        try:
            more = True
            while more:
                offset, lines, more = acc_native.call(
                    None, "session_watch", action="read", path=path_key, offset=offset)
                for line in lines:
                    if process_session_line(state, path, line):
                        announced += 1
            offsets[path_key] = offset
        except Exception as exc:
            append_log(f"session watch failed {path}: {exc}")
            offsets[path_key] = size
    print(announced, file=sys.stderr)
    return announced


def clean_stale_agents(state: dict) -> list[str]:
    """Remove tracker entries for exited agents.
    Parameters: state - mutable tracker state.
    Returns: removed labels or tokens.
    """
    print("state=<tracker>", file=sys.stderr)
    removed = []
    agents = state.get("agents", {})
    tokens = list(agents)
    pids = [int(agents[token].get("pid") or 0) for token in tokens]
    for index in acc_native.call(None, "session_watch", action="agents", pids=pids):
        token = tokens[index]
        removed.append(agents.pop(token).get("label") or token)
    if removed:
        append_log("stale removed: " + ", ".join(removed))
    print("removed=<redacted identifiers>", file=sys.stderr)
    return removed


def clean_stale_queue_items(state: dict) -> list[str]:
    """Remove stale running entries from the Local queue.
    Parameters: state - mutable tracker state.
    Returns: affected queue identifiers.
    """
    print("state=<tracker>", file=sys.stderr)
    removed = []
    items = [item for item in state.get("qwen_queue", []) if item.get("status") in {"queued", "running"}]
    jobs = [(item["status"], int(item.get("owner_pid") or 0)) for item in items]
    for index, patch in acc_native.call(None, "session_watch", action="queue", jobs=jobs):
        item = items[index]
        item.update(patch)
        removed.append(item.get("id", "unknown"))
    if removed:
        append_log("stale queue removed: " + ", ".join(removed))
    print("removed=<redacted identifiers>", file=sys.stderr)
    return removed
