"""codex-agent-tracker — turn lifecycle and afk/cx-floor commands.
"""
import os
import re
import sys
import time




# Claude Code submits these through the prompt hook, although no user typed them.
_AUTOMATIC_NOTICE = re.compile(
    r"\s*(?:<task-notification>\s*<task-id>|Another Claude session sent a message:\s*<agent-message\s)"
)


def is_automatic_notice(prompt: str) -> bool:
    """Recognize background task results and agent messages delivered as prompts.

    The hook may clip long text, so only the opening markup is checked.

    Parameters: prompt - text received by the prompt hook.
    Returns: True when the text is a harness notice instead of a user request.
    """
    print("prompt=<redacted>")
    result = _AUTOMATIC_NOTICE.match(prompt) is not None
    print(result)
    return result


def reset_prompt_workflow(agent: dict, turn_id: str, prompt: str, submitted_at: str,
                          keep_plan: bool = False) -> bool:
    """Publish an accepted prompt without requiring the lifecycle write lock.

    Promptless hooks keep unfinished work, but start fresh after a completed plan.

    Parameters: agent - snapshot or locked agent record; turn_id - native turn id;
        prompt - submitted text; submitted_at - hook receipt timestamp;
        keep_plan - continue the saved plan even when it is complete.
    Returns: True when this accepted prompt advances its UI checkpoint.
    """
    print(f"agent=<redacted> turn_id={turn_id} prompt=<redacted> submitted_at={submitted_at} "
          f"keep_plan={keep_plan}")
    duplicate = bool(agent.get("active_turn") and
                     (not turn_id or agent.get("active_turn_id", "") == turn_id))
    timestamp = parse_time(submitted_at)
    if timestamp is None or (duplicate and not prompt):
        print(False)
        return False
    boot_continuation = agent.get("kind") != "codex" and prompt == BOOT_CONTINUATION_PROMPT
    retain_plan = keep_plan
    if not keep_plan and not prompt and not duplicate and not boot_continuation:
        for row in list_sessions():
            env = row.get("launch_env") or {}
            if isinstance(env, dict) and env.get("ACC_FEATURE_KEY") == agent.get("feature_key"):
                source = workflow_request_source(row)
                if source is not None and read_workflow_request(source):
                    from agent_workflow_status import read_workflow_progress

                    progress = read_workflow_progress(source)
                    retain_plan = progress.ended != "Complete" or bool(progress.unreported)
                break
    result = restart_agent_workflow(agent, timestamp.timestamp(), prompt, deduplicate=duplicate, turn_id=turn_id,
                                    new_plan=not duplicate and not boot_continuation, steering=duplicate,
                                    retain_plan=retain_plan)
    print(result)
    return result


def cmd_vibe_resumed_turn(args: argparse.Namespace) -> int:
    """Print the turn that a resumed Vibe conversation carries across a reboot.

    The native Vibe hook asks once for each resumed session.
    Parameters: args - session and transcript directory.
    Returns: zero, with an empty line when no turn needs recovery.
    """
    print(f"session={args.session} transcript={args.transcript}", file=sys.stderr)
    transcript = Path(args.transcript)
    entry = get_session(args.session)
    turn_id = recover_vibe_resumed_turn(entry, transcript.name, transcript, STATE_DIR) if entry else ""
    print(turn_id)
    print(0, file=sys.stderr)
    return 0


def cmd_turn_start(args) -> int:
    """Handle the turn start command.

    Claude/Cline/Grok sessions have no ACC wrapper or session-log watch, so
    their lifecycle hooks forward each user prompt here. Re-arming the finish
    dedupe key on every new turn is what lets the matching ``turn-complete``
    speak again for the second and later prompts of an interactive session.
    The prompt hook and native scanner share one start per turn. Launcher
    registration remains silent.

    Parameters: args - parsed token, native turn identifier and submitted prompt.
    Returns: zero after handling or ignoring the lifecycle hook.
    """
    print("args=<redacted turn start>")
    token = getattr(args, "token", "") or ""
    turn_id = getattr(args, "turn_id", "") or ""
    prompt = getattr(args, "prompt", "") or ""
    # A subagent report starts a turn but continues the plan that launched it.
    notice = is_automatic_notice(prompt)
    if notice:
        prompt = ""
    if not token:
        print(0)
        return 0
    submitted_at = now()
    preview = load_state().get("agents", {}).get(token) or {}
    if preview.get("kind") == "opencode" and os.environ.get("ACC_RUN_ID") == token:
        native_id = os.environ.get("ACC_OPENCODE_RUNTIME_ID", "")
        if native_id:
            bind_opencode_runtime_session(
                os.environ.get("ACC_OPENCODE_SESSION_ID", ""), preview.get("feature_key", ""), native_id,
            )
    native_vibe_resume = preview.get("kind") == "vibe" and bool(turn_id) and not prompt
    preview_reset = not native_vibe_resume and reset_prompt_workflow(
        preview, turn_id, prompt, submitted_at, notice)
    with locked_state() as state:
        agent = state.get("agents", {}).get(token)
        if not agent:
            append_log(f"turn start ignored unknown token={token}")
            print(0)
            return 0
        if preview_reset and prompt and agent.get("feature_key") == preview.get("feature_key"):
            agent["workflow_prompt_signature"] = preview["workflow_prompt_signature"]
        active_turn_id = agent.get("active_turn_id", "")
        if turn_id and turn_id in {
            agent.get("session_completion_turn_id"), agent.get("last_completed_hook_turn_id"),
        }:
            print(0)
            return 0
        if agent.get("active_turn") and turn_id and not active_turn_id:
            agent["active_turn_id"] = active_turn_id = turn_id
        if agent.get("active_turn") and (not turn_id or active_turn_id == turn_id):
            if not turn_id and prompt:
                reset_prompt_workflow(agent, turn_id, prompt, submitted_at)
            append_log(
                f"turn start ignored duplicate token={token} turn_id={turn_id or '-'}"
            )
            print(0)
            return 0
        if prompt:
            maybe_mark_phrase_automation_note_done(agent, prompt, log=append_log)
        if not native_vibe_resume:
            reset_prompt_workflow(agent, turn_id, prompt, submitted_at, notice)
        from antigravity_status import is_antigravity_continuation

        resumed = not prompt and is_antigravity_continuation(agent.get("kind"), turn_id)
        agent["active_turn"] = True
        agent["active_started_at"] = (resumed and agent.get("active_started_at")) or now()
        agent["active_turn_id"] = turn_id
        agent.pop("opencode_input_requests", None)
        agent.pop("session_completion_pending_hook", None)
        agent.pop("session_completion_turn_id", None)
        agent["show_until"] = None
        rearm_finish_announcement(state, agent.get("queue_id", ""), token)
        append_log(
            f"turn start {agent.get('kind')} {agent.get('label')} "
            f"source=hook turn_id={turn_id or '-'}"
        )
        if not native_vibe_resume and not resumed:
            announce_prompt_start_async(agent)
        claim_all_agents_finished(hook_running_snapshot(state, state_dir=STATE_DIR), state_dir=STATE_DIR)
    print(0)
    return 0


def final_turn_completion_message(state: dict, agent: dict) -> str | None:
    """Include the last turn’s completion text in the all-finished announcement.

    Parameters: state - locked tracker state after completion; agent - completed agent metadata.
    Returns: combined text for the final turn, original explicit text for an earlier finish, or None when fallback already announced the transition.
    """
    print(f"state={state} agent={agent}")
    message = agent.get("completion_message", "").strip()
    snapshot = hook_running_snapshot(state, state_dir=STATE_DIR)
    claim = claim_all_agents_finished(
        snapshot, state_dir=STATE_DIR,
        completed_hook=(agent.get("token", ""), agent.get("active_started_at") or ""),
    )
    if claim is None:
        print(None)
        return None
    if not claim:
        print(message)
        return message
    finish_key = agent.get("queue_id") or agent.get("token", "")
    if not agent.get("voice") or finish_key in state.get("finish_announcements", {}):
        announce_zero_running_agents(STATE_DIR)
        print(message)
        return message
    result = all_agents_finished_message(agent_completion_text(agent))
    print(result)
    return result


def agent_completion_text(agent: dict) -> str:
    """Resolve the final agent's normal spoken completion text.

    Parameters: agent - finished turn's voice and project metadata.
    Returns: explicit speech, a cached feature title, or the usual generic agent wording.
    """
    print(f"agent={agent}")
    project_path = agent.get("project_path") or agent.get("cwd", "")
    project_name = agent.get("project_name", "")
    message = agent.get("completion_message", "").strip() or stored_completion_message(
        project_name, project_path, agent.get("feature_key", "")
    )
    if not message:
        label = voice_label(agent.get("agent_display", ""), agent.get("label", ""), agent.get("kind", ""))
        display_label = label if label in {"codex", "claude"} else (label.capitalize() if label else "Agent")
        if project_path:
            message = f"{display_label} finished on {os.path.basename(os.path.normpath(project_path.strip()))}"
        elif project_name:
            message = f"Finished working on Project {project_name}"
        else:
            message = f"{display_label} ended"
    print(message)
    return message


def cmd_turn_input(args) -> int:
    """Track unresolved OpenCode input requests for the current foreground turn.

    Parameters: args - tracker token, active turn id, request id and input event.
    Returns: zero after a matching update or an ignored stale event.
    """
    print(f"args={args}", file=sys.stderr)
    with locked_state() as state:
        agent = state.get("agents", {}).get(args.token)
        if (agent and agent.get("kind") == "opencode" and agent.get("active_turn")
                and agent.get("active_turn_id") == args.turn_id):
            requests = agent.setdefault("opencode_input_requests", {})
            if args.event == "waiting":
                requests[args.request_id] = True
            else:
                requests.pop(args.request_id, None)
            entry = get_session(os.environ.get("ACC_OPENCODE_SESSION_ID", ""))
            if entry and (entry.get("launch_env") or {}).get("ACC_FEATURE_KEY") == agent.get("feature_key"):
                plan = workflow_request_source(entry)
                if plan is not None:
                    update_workflow_recovery(plan, turn_id=args.turn_id, awaiting_input=bool(requests))
    print(0, file=sys.stderr)
    return 0


def cmd_turn_complete(args) -> int:
    """End a matching native turn, deferring workflow completion and speech for active goals.

    Parameters: args - parsed token, queue, native turn and status arguments.
    Returns: zero after processing or rejecting a stale end hook.
    """
    print(f'args={args}')
    complete_tracked_turn(
        args.queue_id, getattr(args, "token", "") or "", getattr(args, "turn_id", "") or "", args.status,
    )
    print(0)
    return 0


def complete_tracked_turn(
    queue_id: str,
    token: str,
    turn_id: str,
    status: int,
    *,
    feature_key: str | None = None,
    completion_message: str = "",
    native_fallback: bool = False,
) -> bool:
    """Finish a tracked turn and queue its speech under the shared lifecycle lock.

    Thin wrapper delegating to _complete_tracked_turn_impl.
    Parameters: queue_id, token, turn_id, status, feature_key, completion_message, native_fallback.
    Returns: the _complete_tracked_turn_impl result.
    """
    print(f"queue_id={queue_id}, token={token}, turn_id={turn_id}, status={status}, feature_key={feature_key}, completion_message={completion_message}, native_fallback={native_fallback}", file=sys.stderr)
    _result = _complete_tracked_turn_impl(queue_id, token, turn_id, status, feature_key=feature_key, completion_message=completion_message, native_fallback=native_fallback)
    print(_result, file=sys.stderr)
    return _result

def _complete_tracked_turn_impl(
    queue_id: str,
    token: str,
    turn_id: str,
    status: int,
    *,
    feature_key: str | None = None,
    completion_message: str = "",
    native_fallback: bool = False,
) -> bool:
    """Finish a tracked turn and queue its speech under the shared lifecycle lock.

    Parameters: queue_id - optional queue item selector; token - tracked wrapper identity;
        turn_id - optional native turn identity; status - native exit status;
        feature_key - direct hook launch key to check against the wrapper, or None for a lifecycle command;
        completion_message - optional explicit wording from a direct finish hook;
        native_fallback - claim only the same pending native completion.
    Returns: True when the tracked wrapper matched, including repeats and stale hooks.
    """
    print(f"queue_id={queue_id} token={token} turn_id={turn_id} status={status} "
          f"feature_key={feature_key} completion_message={completion_message} native_fallback={native_fallback}")
    if not queue_id and not token:
        print(False)
        return False
    matched = False
    should_spawn_interrupt_processor = False
    with locked_state() as state:
        prune_retired_end_hook_agents(state)
        completed_agent = None
        if queue_id:
            for item in state.get("qwen_queue", []):
                if item.get("id") == queue_id and item.get("status") in {"queued", "running"}:
                    item["status"] = "done" if status == 0 else "failed"
                    item["finished_at"] = now()
                    append_log(f"queue complete {queue_id} status={status}")
                    break
        candidates = list(state.get("agents", {}).values()) + list(
            state.get("retired_end_hook_agents", {}).values()
        )
        for agent in candidates:
            if (queue_id and agent.get("queue_id") == queue_id) or (token and agent.get("token") == token):
                launch_key = agent.get("feature_key")
                if feature_key is not None and launch_key and feature_key != launch_key:
                    continue
                matched = True
                pending_hook = bool(agent.get("session_completion_pending_hook"))
                active_turn_id = agent.get("active_turn_id", "") or (
                    agent.get("session_completion_turn_id", "") if pending_hook else ""
                )
                if native_fallback and (not pending_hook or turn_id != active_turn_id):
                    break
                if not agent.get("active_turn") and not pending_hook:
                    append_log(
                        f"turn complete ignored inactive token={token or agent.get('token', '')} "
                        f"turn_id={turn_id or '-'}"
                    )
                    break
                if turn_id and active_turn_id and turn_id != active_turn_id:
                    append_log(
                        f"turn complete ignored stale token={token or agent.get('token', '')} "
                        f"turn_id={turn_id} active_turn_id={active_turn_id}"
                    )
                    break
                completed_agent = agent
                agent["active_turn"] = False
                if not pending_hook:
                    agent["active_completed_at"] = now()
                agent["active_turn_id"] = ""
                agent.pop("opencode_input_requests", None)
                agent["last_completed_hook_turn_id"] = turn_id or active_turn_id
                agent.pop("session_completion_pending_hook", None)
                agent.pop("session_completion_turn_id", None)
                agent.pop("session_completion_status", None)
                agent["show_until"] = now()
                retired = state.get("retired_end_hook_agents", {})
                if retired.get(agent.get("token", "")) is agent:
                    retired.pop(agent.get("token", ""), None)
                    append_log(f"retired end hook consumed token={agent.get('token', '')}")
                append_log(
                    f"turn complete {agent.get('kind')} {agent.get('label')} "
                    f"source={'rollout' if native_fallback else 'hook'} turn_id={turn_id or active_turn_id or '-'} status={status}"
                )
                break
        if completed_agent:
            # Stop ends a native turn, including intermediate goal turns. The
            # selected registry account is authoritative after a CX retarget.
            runtime_id = (os.environ.get("CODEX_THREAD_ID", "")
                          if os.environ.get("ACC_RUN_ID") == completed_agent.get("token") else "")
            goal_active = completion_has_active_goal(
                completed_agent.get("feature_key", ""),
                completed_agent.get("codex_home", ""), runtime_id,
            )
            completed_agent["goal_completion_deferred"] = goal_active
            completed_agent["goal_completion_checked_at"] = now()
            native_abort = native_interruption_times(state).get(completed_agent.get("token", ""))
            started_at = parse_time(completed_agent.get("active_started_at"))
            interrupted = (native_fallback and status != 0) or (
                native_abort is not None and (started_at is None or started_at <= native_abort)
            )
            if not goal_active:
                finish_agent_workflow(completed_agent, completed_agent.get('active_completed_at') or now(),
                                      'Interrupted' if interrupted or status != 0 else 'Complete')
            if goal_active:
                append_log(f"finish speech suppressed for active goal token={completed_agent.get('token', '')}")
            elif not interrupted:
                finish_key = queue_id or completed_agent.get("token", "") or token
                speech_agent = completed_agent
                if completion_message:
                    speech_agent = {**completed_agent, "completion_message": completion_message}
                speech_text = final_turn_completion_message(state, speech_agent)
                if speech_text is not None:
                    announce_finish_once(
                        state,
                        finish_key,
                        voice_label(
                            completed_agent.get("agent_display", ""),
                            completed_agent.get("label", ""),
                            completed_agent.get("kind", ""),
                        ),
                        completed_agent.get("voice", ""),
                        completed_agent.get("codex_home", ""),
                        completed_agent.get("project_name", ""),
                        completed_agent.get("project_path") or completed_agent.get("cwd", ""),
                        completed_agent.get("task_description", ""),
                        speech_text,
                        completed_agent.get("model_name", ""),
                        completed_agent.get("feature_key", ""),
                        int(completed_agent.get("child_pid") or completed_agent.get("pid") or 0),
                    )
            else:
                append_log(f"finish speech suppressed for interrupted turn token={completed_agent.get('token', '')}")
            if completed_agent.get("kind") == "qwen":
                queue_qwen_interrupt(state, completed_agent, "notify-turn-complete")
                should_spawn_interrupt_processor = True
        update_all_finished_announcement(state)
    if should_spawn_interrupt_processor:
        spawn_pending_qwen_interrupt_processor()
    print(matched)
    return matched


def cmd_process_pending_qwen_interrupts(args) -> int:
    """Handle the process pending qwen interrupts command."""
    if args.delay > 0:
        time.sleep(args.delay)
    with locked_state() as state:
        process_pending_qwen_interrupts(state)
    return 0


def cmd_set_child_pid(args) -> int:
    """Handle the set child pid command."""
    with locked_state() as state:
        agent = state.get("agents", {}).get(args.token)
        if not agent:
            return 1
        agent["child_pid"] = args.pid
        append_log(f"child pid {agent.get('kind')} {agent.get('label')} wrapper={agent.get('pid')} child={args.pid}")
    return 0


def cmd_latest_session_id(args) -> int:
    """Handle the latest session id command."""
    session_id = latest_session_id(args.kind, args.cwd, args.codex_home)
    if not session_id:
        return 1
    print(session_id)
    return 0
