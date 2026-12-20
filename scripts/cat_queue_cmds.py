"""codex-agent-tracker — qwen queue and supergoal commands.
"""
import os
import sys
import time
from datetime import datetime, timezone




def cmd_supergoal_search(args) -> int:
    """Handle the supergoal search command."""
    print(fetch_supergoal_research(args.repo or ""))
    return 0


def queue_qwen_turn(
    prompt: str,
    resume: bool = False,
    session_id: str = "",
    resume_all: bool = False,
    completion_message: str = "",
    reasoning_effort: str | None = None,
    note_text: str | None = None,
    image_paths: list[str] | None = None,
    no_skills: bool = False,
    model: str | None = None,
) -> int:
    """Queue a Qwen turn and carry fresh-note linkage through slot waiting.

    Parameters: prompt - task prompt; resume - whether to continue a session; session_id - conversation identifier; resume_all - whether to browse all repositories; completion_message - completion announcement; reasoning_effort - requested reasoning tier; note_text - original note prompt; image_paths - validated attached images; no_skills - whether to bypass the launch-time skill filter; model - explicit model identifier.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"prompt={prompt} resume={resume} session_id={session_id} resume_all={resume_all} completion_message={completion_message} reasoning_effort={reasoning_effort} note_text={note_text} image_paths={image_paths} no_skills={no_skills} model={model}", file=sys.stderr)
    if not prompt and not resume:
        print("qa requires a prompt.", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    copy_prompt = prompt
    prompt = annotate_agent_prompt("qwen", prompt, no_skills=no_skills)
    project_path = (
        resolve_resume_project_root(os.getcwd())
        if resume and not resume_all
        else resolve_project_root(os.getcwd())
    )
    project_name = human_project_name(project_path)
    prefix = "qr" if resume else "qa"
    item_id = f"{prefix}-{int(time.time())}-{os.getpid()}"
    lmstudio_model = model or os.environ.get("CODEX_AGENT_LMSTUDIO_MODEL", "").strip()
    if not lmstudio_model:
        lmstudio_model = persisted_lmstudio_model()
    phrase_link_env: dict[str, str] = {}
    attach_phrase_automation_linkage(
        "qwen",
        project_path,
        phrase_link_env,
        note_text=note_text,
        model=lmstudio_model or None,
        reasoning_effort=reasoning_effort,
        resume=resume,
    )
    with locked_state() as state:
        state.setdefault("qwen_queue", []).append({
            "id": item_id,
            "kind": "qwen",
            "project_path": project_path,
            "project_name": project_name,
            "prompt": prompt,
            "copy_prompt": copy_prompt,
            "no_skills": no_skills,
            "image_paths": list(image_paths or []),
            "completion_message": completion_message or "",
            "resume": resume,
            "session_id": session_id,
            "resume_all": resume_all,
            "lmstudio_model": lmstudio_model,
            "reasoning_effort": reasoning_effort,
            "created_at": now(),
            "status": "queued",
            "owner_pid": os.getpid(),
            "phrase_automation_note_id": phrase_link_env.get(
                PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV, ""
            ),
            "phrase_automation_notes_file": phrase_link_env.get(
                PHRASE_AUTOMATION_NOTES_FILE_ENV, ""
            ),
        })
    append_log(f"queue qwen {'resume ' if resume else ''}{item_id} {project_path}")
    print(f"Queued Local {item_id} for {project_name}. Waiting for local GPU slot.", flush=True)
    _selector_result = wait_for_qwen_slot_and_exec(item_id)
    print(_selector_result, file=sys.stderr)
    return _selector_result


def cmd_queue_qwen(args) -> int:
    """Handle the queue qwen command.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    project_path = resolve_project_root()
    raw_prompt = prompt_from_args_or_stdin(args.prompt, allow_empty=getattr(args, "commit_mode", False))
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not raw_prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    commit_mode = getattr(args, "commit_mode", False)
    if not raw_prompt and not commit_mode:
        print(f"{getattr(args, 'command', 'qa')} requires a prompt.", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    project_name = human_project_name(project_path)
    prompt = raw_prompt
    if should_prefix_goal(args, supergoal_requested):
        prompt = prefix_goal(prompt)
    research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    if commit_mode:
        # Commit flows speak an explicit "commit complete" message, so keep the
        # raw prompt as the title rather than spending an OpenRouter call.
        set_terminal_prompt_title(build_window_title(raw_prompt, project_path))
    else:
        set_launch_prompt_title("qwen", raw_prompt, project_path)
    if commit_mode:
        prompt = apply_commit_skill(prompt)
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    kwargs = {}
    if commit_mode:
        kwargs["completion_message"] = completion_message_for_project(project_name)
    _selector_result = queue_qwen_turn(
        prompt,
        model=getattr(args, "model", None) or None,
        resume=False,
        note_text=launch_note_text(args, raw_prompt, commit_mode=commit_mode),
        image_paths=getattr(args, "images", []),
        reasoning_effort=(
            getattr(args, "reasoning_effort", None)
            or os.environ.get("QWEN_CODEX_REASONING_EFFORT", "high")
        ),
        no_skills=getattr(args, "no_skills", False),
        **kwargs,
    )
    print(_selector_result, file=sys.stderr)
    return _selector_result


def cmd_resume_qwen(args) -> int:
    """Resume a qwen session.

    Thin wrapper delegating to _cmd_resume_qwen_impl.
    Parameters: args.
    Returns: the _cmd_resume_qwen_impl result.
    """
    print(f"args={args}", file=sys.stderr)
    _result = _cmd_resume_qwen_impl(args)
    print(_result, file=sys.stderr)
    return _result

def _cmd_resume_qwen_impl(args) -> int:
    """Resume a qwen session.

    If no prompt is provided and stdin is a TTY, qwen shows its interactive
    session picker. ``qr`` scopes the picker to the current repo (``qwen
    resume``); ``qra`` sets ``resume_all`` so it spans every repo (``qwen resume
    --all``). Checks parallelism before launching to avoid running two qwen
    agents at once.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    resume_all = getattr(args, "resume_all", False)
    project_path = (
        resolve_project_root() if resume_all else resolve_resume_project_root()
    )

    picker_requested = not args.prompt and not args.session_id and sys.stdin.isatty()

    # When no args are given on a TTY, show qwen's full interactive session picker.
    if picker_requested:
        prompt = ""
    else:
        prompt = prompt_from_args_or_stdin(args.prompt) or ""

    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if not prompt and not args.session_id and not picker_requested:
        print("qr requires a prompt.", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if prompt and should_prefix_goal(args, supergoal_requested):
        prompt = prefix_goal(prompt)
    research = fetch_supergoal_research(supergoal_repo) if prompt and supergoal_requested else ""
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    # Try direct launch first (like cr does for codex); fall back to queue if no slot.
    with locked_state() as state:
        clean_stale_agents(state)
        scan_live_agents(state)
        process_pending_qwen_interrupts(state)
        clean_stale_queue_items(state)
        mark_running_queue_done(state)
        parallelism = int(state.get("settings", {}).get("qwen_parallelism", DEFAULT_QWEN_PARALLELISM) or 1)
    if running_qwen_count(state) < parallelism:
        # Direct launch — same path as cr/launch_agent for codex.
        copy_prompt = prompt
        no_skills = getattr(args, "no_skills", False)
        prompt = annotate_agent_prompt("qwen", prompt, no_skills=no_skills)
        project_name = human_project_name(project_path)
        with locked_state() as state:
            instance = active_project_instance_number(state, project_path, "qwen")
        env = agent_metadata_env("qwen", project_path, project_name, instance)
        env["CODEX_AGENT_FOLLOWUP_CHAIN"] = "1"
        command = [AGENT_TYPES["qwen"]["command"], *AGENT_TYPES["qwen"].get("args", [])]
        command.extend(programming_prompt_launch_args("qwen", no_skills=no_skills))
        if not resume_all:
            command.extend(["--cd", project_path])
        command.extend(runtime_selector_args("qwen", getattr(args, "model", None), getattr(args, "reasoning_effort", None)))
        command.append("resume")
        if resume_all:
            command.append("--all")
        if args.session_id:
            command.append(args.session_id)
        if prompt:
            command.append(prompt)
        exec_agent_command(
            "qwen",
            project_path,
            env,
            PromptLaunchCommand(command, copy_prompt=copy_prompt),
        )
        _selector_result = 127
        print(_selector_result, file=sys.stderr)
        return _selector_result
    # No slot available — fall back to the same queue path without prompt mutation.
    selector_options = {}
    if getattr(args, "model", None):
        selector_options["model"] = args.model
    if getattr(args, "reasoning_effort", None) is not None:
        selector_options["reasoning_effort"] = args.reasoning_effort
    _selector_result = queue_qwen_turn(
        prompt,
        resume=True,
        session_id=args.session_id,
        resume_all=resume_all,
        no_skills=getattr(args, "no_skills", False),
        **selector_options,
    )
    print(_selector_result, file=sys.stderr)
    return _selector_result


def cmd_queue_list(_args) -> int:
    """Handle the queue list command."""
    with locked_state() as state:
        clean_stale_queue_items(state)
        print_queue(state)
    return 0


def cmd_queue_cancel(args) -> int:
    """Handle the queue cancel command."""
    with locked_state() as state:
        for item in state.get("qwen_queue", []):
            if item.get("id") == args.id and item.get("status") == "queued":
                item["status"] = "cancelled"
                item["finished_at"] = now()
                append_log(f"queue cancel {args.id}")
                print(f"Cancelled {args.id}.")
                return 0
    print(f"No queued item found for {args.id}.", file=sys.stderr)
    return 1


def cmd_queue_retry(args) -> int:
    """Handle the queue retry command."""
    with locked_state() as state:
        for item in state.get("qwen_queue", []):
            if item.get("id") == args.id and item.get("status") in {"failed", "cancelled", "done"}:
                previous_status = item.get("status")
                item["status"] = "queued"
                item["started_at"] = None
                item["finished_at"] = None
                item["token"] = None
                append_log(f"queue retry {args.id} previous_status={previous_status}")
                print(f"Requeued {args.id}.")
                return 0
    print(f"No retryable item found for {args.id}.", file=sys.stderr)
    return 1


def cmd_queue_clear_done(_args) -> int:
    """Handle the queue clear done command."""
    with locked_state() as state:
        before = len(state.get("qwen_queue", []))
        state["qwen_queue"] = [
            item for item in state.get("qwen_queue", [])
            if item.get("status") not in {"done", "failed", "cancelled"}
        ]
        removed = before - len(state["qwen_queue"])
        append_log(f"queue clear done removed={removed}")
    print(f"Removed {removed} completed queue item(s).")
    return 0


def running_qwen_count(state: dict) -> int:
    """Count queued and directly tracked Qwen turns."""
    queue_running = sum(1 for item in state.get("qwen_queue", []) if item.get("status") == "running")
    active_qwen_turns = sum(
        1
        for agent in state.get("agents", {}).values()
        if agent.get("kind") == "qwen" and agent.get("active_turn")
    )
    return max(queue_running, active_qwen_turns)


def wait_for_qwen_slot_and_exec(item_id: str) -> int:
    """Wait for Qwen capacity, then execute the queued item.

    Thin wrapper delegating to _wait_for_qwen_slot_and_exec_impl.
    Parameters: item_id.
    Returns: the _wait_for_qwen_slot_and_exec_impl result.
    """
    print(f"item_id={item_id}", file=sys.stderr)
    _result = _wait_for_qwen_slot_and_exec_impl(item_id)
    print(_result, file=sys.stderr)
    return _result

def _wait_for_qwen_slot_and_exec_impl(item_id: str) -> int:
    """Wait for Qwen capacity, then execute the queued item.

    Parameters: item_id - queued turn identifier.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"item_id={item_id}", file=sys.stderr)
    while True:
        exec_payload = None
        with locked_state() as state:
            clean_stale_agents(state)
            scan_live_agents(state)
            process_pending_qwen_interrupts(state)
            clean_stale_queue_items(state)
            mark_running_queue_done(state)
            parallelism = int(state.get("settings", {}).get("qwen_parallelism", DEFAULT_QWEN_PARALLELISM) or 1)
            item = next((entry for entry in state.get("qwen_queue", []) if entry.get("id") == item_id), None)
            if not item:
                print(f"Queue item {item_id} disappeared.", file=sys.stderr)
                _selector_result = 1
                print(_selector_result, file=sys.stderr)
                return _selector_result
            if item.get("status") == "cancelled":
                print(f"Queue item {item_id} was cancelled.", file=sys.stderr)
                _selector_result = 1
                print(_selector_result, file=sys.stderr)
                return _selector_result
            queued_before = [
                entry for entry in state.get("qwen_queue", [])
                if entry.get("status") == "queued"
                and entry.get("created_at", "") < item.get("created_at", "")
            ]
            if not queued_before and running_qwen_count(state) < parallelism:
                instance = active_project_instance_number(state, item["project_path"], "qwen")
                item["status"] = "running"
                item["started_at"] = now()
                item["instance_number"] = instance
                env = agent_metadata_env(
                    "qwen",
                    item["project_path"],
                    item["project_name"],
                    instance,
                    item.get("completion_message", ""),
                )
                env["CODEX_AGENT_QUEUE_ID"] = item["id"]
                if item.get("lmstudio_model"):
                    env["CODEX_AGENT_LMSTUDIO_MODEL"] = item["lmstudio_model"]
                    env["CODEX_AGENT_MODEL_NAME"] = model_metadata_label("qwen", item["lmstudio_model"])
                for field, env_name in (
                    (
                        "phrase_automation_note_id",
                        PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID_ENV,
                    ),
                    (
                        "phrase_automation_notes_file",
                        PHRASE_AUTOMATION_NOTES_FILE_ENV,
                    ),
                ):
                    if item.get(field):
                        env[env_name] = item[field]
                command = [AGENT_TYPES["qwen"]["command"], *AGENT_TYPES["qwen"].get("args", [])]
                command.extend(programming_prompt_launch_args("qwen", no_skills=item.get("no_skills", False)))
                command.extend(runtime_selector_args("qwen", item.get("lmstudio_model"), item.get("reasoning_effort")))
                command, queued_prompt = apply_image_inputs(
                    "qwen",
                    command,
                    item.get("prompt", ""),
                    item.get("image_paths", []),
                )
                if item.get("resume"):
                    if not item.get("resume_all"):
                        command.extend(["--cd", item["project_path"]])
                    command.append("resume")
                    if item.get("resume_all"):
                        command.append("--all")
                    if item.get("session_id"):
                        command.append(item["session_id"])
                if queued_prompt:
                    command.append(queued_prompt)
                command = PromptLaunchCommand(
                    command,
                    copy_prompt=str(item.get("copy_prompt") or ""),
                )
                append_log(f"queue exec qwen {item_id}")
                exec_payload = (item["project_path"], env, command)
        if exec_payload:
            delay = float(os.environ.get("AGENT_COMMAND_CENTER_QWEN_HANDOFF_DELAY", "0"))
            if delay:
                time.sleep(delay)
            project_path, env, command = exec_payload
            exec_agent_command("qwen", project_path, env, command)
            _selector_result = 127
            print(_selector_result, file=sys.stderr)
            return _selector_result
        time.sleep(2)
    print(None, file=sys.stderr)


def queue_worker_tick() -> int:
    """Start queued Qwen work while capacity is available."""
    with locked_state() as state:
        clean_stale_agents(state)
        scan_live_agents(state)
        process_pending_qwen_interrupts(state)
        clean_stale_queue_items(state)
        mark_running_queue_done(state)
        update_all_finished_announcement(state)
    return 0


def mark_running_queue_done(state: dict) -> None:
    """Finish queue entries that no active agent owns."""
    active_queue_ids = {
        agent.get("queue_id")
        for agent in state.get("agents", {}).values()
        if agent.get("queue_id")
    }
    for item in state.get("qwen_queue", []):
        if item.get("status") == "running" and item.get("id") not in active_queue_ids:
            try:
                started = datetime.fromisoformat(item.get("started_at", ""))
                age = (datetime.now(timezone.utc) - started).total_seconds()
            except Exception:
                age = 999
            if age < 10:
                continue
            item["status"] = "done"
            item["finished_at"] = item.get("finished_at") or now()
            append_log(f"queue orphan done {item.get('id', '')} age={age:.0f}s")


def cmd_queue_worker(_args) -> int:
    """Handle the queue worker command."""
    print("Agent Command Center Local queue worker. Detach tmux with Ctrl-b, then d.", flush=True)
    while True:
        try:
            launched = queue_worker_tick()
            with locked_state() as state:
                clean_stale_agents(state)
                scan_live_agents(state)
                process_pending_qwen_interrupts(state)
                clean_stale_queue_items(state)
                mark_running_queue_done(state)
                update_all_finished_announcement(state)
                counts = queue_counts(state)
            print(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} queue {counts} launched={launched}", flush=True)
        except KeyboardInterrupt:
            return 130
        except Exception as exc:
            append_log(f"queue worker error: {exc}")
            print(f"queue worker error: {exc}", file=sys.stderr, flush=True)
        time.sleep(2)
