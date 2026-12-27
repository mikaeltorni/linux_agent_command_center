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
    print(f"prompt=<private> resume={resume} session_id=<private> resume_all={resume_all} completion_message=<private> reasoning_effort={reasoning_effort} note_text=<private> image_paths=<private> no_skills={no_skills} model={model}", file=sys.stderr)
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
    seconds = int(time.time())
    lmstudio_model = (
        model
        or os.environ.get("ACC_LMSTUDIO_MODEL", "").strip()
        or os.environ.get("QWEN_CODEX_LMSTUDIO_MODEL", "").strip()
        or resolve_lmstudio_model_override(os.environ.get("LMLA_MAIN_MODEL", "").strip())
    )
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
        item = acc_native.call(
            None, "queue_launch", action="item", seconds=seconds, pid=os.getpid(), created=now(),
            resume=resume, fields=dict(
                project_path=project_path, project_name=project_name, prompt=prompt,
                copy_prompt=copy_prompt, no_skills=no_skills, image_paths=list(image_paths or []),
                completion_message=completion_message or "", session_id=session_id, resume_all=resume_all,
                lmstudio_model=lmstudio_model, reasoning_effort=reasoning_effort,
                phrase_automation_note_id=phrase_link_env.get(KBW_IN_PROGRESS_NOTE_ID_ENV, ""),
                phrase_automation_notes_file=phrase_link_env.get(KBW_NOTES_FILE_ENV, ""),
            ),
        )
        state.setdefault("qwen_queue", []).append(item)
        item_id = item["id"]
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
    print("args=<private>", file=sys.stderr)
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

    If no prompt is provided and stdin is a TTY, qwen shows its interactive
    session picker. ``qr`` scopes the picker to the current repo (``qwen
    resume``); ``qra`` sets ``resume_all`` so it spans every repo (``qwen resume
    --all``). Checks parallelism before launching to avoid running two qwen
    agents at once.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print("args=<private>", file=sys.stderr)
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
    no_skills = getattr(args, "no_skills", False)
    model = getattr(args, "model", None)
    effort = getattr(args, "reasoning_effort", None)
    with locked_state() as state:
        clean_stale_agents(state)
        scan_live_agents(state)
        process_pending_qwen_interrupts(state)
        clean_stale_queue_items(state)
        mark_running_queue_done(state)
        parallelism = int(state.get("settings", {}).get("qwen_parallelism", DEFAULT_QWEN_PARALLELISM) or 1)
        direct = running_qwen_count(state) < parallelism
    if direct:
        annotated = annotate_agent_prompt("qwen", prompt, no_skills=no_skills)
        with locked_state() as state:
            instance = active_project_instance_number(state, project_path, "qwen")
        env = agent_metadata_env("qwen", project_path, human_project_name(project_path), instance)
        command = _qwen_command(dict(
            project_path=project_path, prompt=annotated, copy_prompt=prompt, no_skills=no_skills,
            lmstudio_model=model, reasoning_effort=effort, resume=True, resume_all=resume_all,
            session_id=args.session_id,
        ), direct=True)
        exec_agent_command("qwen", project_path, env, command)
        result = 127
    else:
        selectors = {}
        if model:
            selectors["model"] = model
        if effort is not None:
            selectors["reasoning_effort"] = effort
        result = queue_qwen_turn(prompt, resume=True, session_id=args.session_id,
                                 resume_all=resume_all, no_skills=no_skills, **selectors)
    print(result, file=sys.stderr)
    return result


def _qwen_command(item, direct=False):
    """Supply runtime arguments and attachments to the native command builder.
    Parameters: item - launch metadata; direct - immediate resume bypassing queue.
    Returns: executable arguments with the original copyable prompt.
    """
    print(f"item=<private> direct={direct}", file=sys.stderr)
    runtime = AGENT_TYPES["qwen"]
    base = [runtime["command"], *runtime.get("args", [])]
    base.extend(programming_prompt_launch_args("qwen", no_skills=item.get("no_skills", False)))
    selectors = runtime_selector_args("qwen", item.get("lmstudio_model"), item.get("reasoning_effort"))
    prompt = item.get("prompt", "")
    if not direct:
        base, prompt = apply_image_inputs("qwen", [*base, *selectors], prompt, item.get("image_paths", []))
        selectors = []
    command = [*base, *acc_native.call(
        None, "queue_decision", action="arguments", selectors=selectors,
        project=item["project_path"], resume=bool(item.get("resume")),
        all=bool(item.get("resume_all")), session=item.get("session_id") or "", prompt=prompt or "",
    )]
    result = PromptLaunchCommand(command, copy_prompt=str(item.get("copy_prompt") or ""))
    print("result=<private>", file=sys.stderr)
    return result


def _queue_snapshot(state):
    """Project job metadata without transferring prompts, note links or other private fields.
    Parameters: state - tracker state under its existing lock.
    Returns: ordered job headers used for native scheduling and completion.
    """
    print("state=<tracker>", file=sys.stderr)
    fields = ("id", "status", "created_at", "started_at")
    result = [{key: str(item.get(key) or "") for key in fields} for item in state.get("qwen_queue", [])]
    print("result=<job headers>", file=sys.stderr)
    return result


def _queue_status(state, action, **fields):
    """Send queue states and caller-specific metadata to the native worker rules.
    Parameters: state - tracker state; action - requested decision; fields - additional operands.
    Returns: the selected decision without mutating state.
    """
    print(f"state=<tracker> action={action} fields=<metadata>", file=sys.stderr)
    statuses = [str(item.get("status", "queued" if action == "counts" else ""))
                for item in state.get("qwen_queue", [])]
    result = acc_native.call(None, "queue_decision", action=action, statuses=statuses, **fields)
    print(result, file=sys.stderr)
    return result


def running_qwen_count(state: dict) -> int:
    """Count queued and directly tracked Qwen turns.
    Parameters: state - tracker state.
    Returns: number of occupied slots.
    """
    print("state=<tracker>", file=sys.stderr)
    agents = [(str(agent.get("kind") or ""), bool(agent.get("active_turn")))
              for agent in state.get("agents", {}).values()]
    result = _queue_status(state, "running", agents=agents)
    print(result, file=sys.stderr)
    return result


def _claim_queued_launch(state, item):
    """Claim the available slot and construct its process inputs under the state lock.
    Parameters: state - locked tracker state; item - selected queue entry.
    Returns: working directory, private environment and launch command.
    """
    print("state=<tracker> item=<private job>", file=sys.stderr)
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
    env.update(acc_native.call(
        None, "queue_launch", action="environment", id=item["id"],
        model=item.get("lmstudio_model") or "",
        links=[(KBW_IN_PROGRESS_NOTE_ID_ENV, item.get("phrase_automation_note_id") or ""),
               (KBW_NOTES_FILE_ENV, item.get("phrase_automation_notes_file") or "")],
    ))
    if item.get("lmstudio_model"):
        env["ACC_MODEL_NAME"] = model_metadata_label("qwen", item["lmstudio_model"])
    command = _qwen_command(item)
    result = (item["project_path"], env, command)
    print("result=<private launch>", file=sys.stderr)
    return result


def wait_for_qwen_slot_and_exec(item_id: str) -> int:
    """Wait for queue priority and capacity, releasing the lock before launching.
    Parameters: item_id - queued turn identifier.
    Returns: one for a withdrawn job or 127 if the launcher returns.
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
            decision = acc_native.call(None, "queue_decision", action="slot", jobs=_queue_snapshot(state),
                                       id=item_id, occupied=running_qwen_count(state), limit=parallelism)
            if decision and "error" in decision:
                print(f"Queue item {item_id} {decision['error']}.", file=sys.stderr)
                print(1, file=sys.stderr)
                return 1
            if decision:
                exec_payload = _claim_queued_launch(state, state["qwen_queue"][decision["index"]])
                append_log(f"queue exec qwen {item_id}")
        if exec_payload:
            delay = float(os.environ.get("ACC_QWEN_HANDOFF_DELAY", "0"))
            if delay:
                time.sleep(delay)
            project_path, env, command = exec_payload
            exec_agent_command("qwen", project_path, env, command)
            _selector_result = 127
            print(_selector_result, file=sys.stderr)
            return _selector_result
        time.sleep(2)
    print(None, file=sys.stderr)


def mark_running_queue_done(state: dict) -> None:
    """Finish queue entries that no active agent owns.
    Parameters: state - tracker state.
    Returns: None.
    """
    print("state=<tracker>", file=sys.stderr)
    owners = [str(agent["queue_id"]) for agent in state.get("agents", {}).values() if agent.get("queue_id")]
    timestamp = int(datetime.now(timezone.utc).timestamp() * 1_000_000)
    changes = acc_native.call(None, "queue_decision", action="finish", jobs=_queue_snapshot(state),
                              owners=owners, time=timestamp)
    for index, micros in changes:
        item = state["qwen_queue"][index]
        item["status"] = "done"
        item["finished_at"] = item.get("finished_at") or now()
        append_log(f"queue orphan done {item.get('id', '')} age={micros / 1e6:.0f}s")
    print(None, file=sys.stderr)


def cmd_queue_worker(_args) -> int:
    """Hand over to the native queue worker.

    Parameters: _args - parsed arguments without options.
    Returns: 1 when the program is missing; otherwise this process becomes the worker.
    """
    print("args=none", file=sys.stderr)
    worker = Path(__file__).resolve().with_name("acc-queue-worker")
    if not worker.is_file():
        print(f"{worker} is missing. Run the Agent Command Center installer.", file=sys.stderr)
        return 1
    os.execv(worker, [str(worker)])
