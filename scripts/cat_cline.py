"""codex-agent-tracker — cline session resume commands.
"""
import subprocess
import sys
import time
from pathlib import Path




def _cline_history_request(mode, **fields):
    """Send only the fields for one native history operation.
    Parameters: mode - operation name; fields - typed arguments for that operation.
    Returns: native result for the selected operation.
    """
    print(f"mode={mode} fields=<private>", file=sys.stderr)
    result = acc_native.call(None, "runtime_recovery", action="cline_history",
                             request={"mode": mode, **fields})
    print("result=<private>", file=sys.stderr)
    return result


def _cline_history_output(project_path, env, *, menu=False):
    """Run the provider with a bounded wait and its prepared environment.
    Parameters: project_path - working directory; env - private launch settings; menu - request 200 entries.
    Returns: native history JSON or an empty list on provider failure.
    """
    print(f"project_path={project_path} env=<private> menu={menu}", file=sys.stderr)
    command = [AGENT_TYPES["cline"]["command"], "history", "--json"]
    if menu:
        command.extend(["--limit", "200"])
    try:
        process = subprocess.run(command, cwd=project_path, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True, timeout=10, check=False)
        history = (process.stdout or "[]") if process.returncode == 0 else "[]"
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        append_log(f"Cline history lookup failed: {exc}")
        history = "[]"
    print("history=<private>", file=sys.stderr)
    return history


def _cline_restore_exists(project_path, env, runtime_id):
    """Check local storage first and fall back to the provider's history.
    Parameters: project_path - workspace; env - prepared Cline environment; runtime_id - conversation ID.
    Returns: whether the requested session exists.
    """
    print(f"project_path={project_path} env=<private> runtime_id=<private>", file=sys.stderr)
    settings = {key: env[key] for key in CLINE_STORAGE_ENV_VARS if key in env}
    settings["hub"] = bool(env.get("CLINE_HUB_ADDRESS", "").strip())
    result = _cline_history_request("local", project=str(Path(project_path).absolute()),
                                    home=str(Path.home()), settings=settings, id=runtime_id)
    if not result:
        result = _cline_history_request("contains", history=_cline_history_output(project_path, env),
                                        id=runtime_id)
    print(result, file=sys.stderr)
    return result


def latest_cline_session_id(project_path: str, *, env: dict[str, str] | None = None) -> str:
    """Return the newest Cline session id for a project from ``cline history``.

    Parameters: project_path - resolved project root used to filter history;
        env - prepared history environment, or None to inherit the current environment.
    Returns: the newest matching native id, or an empty string when unavailable.
    """
    print(f"project_path={project_path} env={object.__repr__(env)}", file=sys.stderr)
    history = _cline_history_output(project_path, env if env is not None else cline_clean_env())
    result = _cline_history_request("project", project=str(project_path), history=history, latest=True)
    print("result=<private>", file=sys.stderr)
    return result


def cline_project_sessions(project_path: str) -> list[dict]:
    """Return Cline history entries for one project, newest first.

    ``cline history`` lists every workspace with no cwd filter, so the
    repo-scoped ``clr`` menu filters the JSON output by ``workspaceRoot``.

    Parameters: project_path - current project directory.
    Returns: matching history rows in descending update order.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    history = _cline_history_output(project_path, cline_clean_env(), menu=True)
    result = _cline_history_request("project", project=str(project_path), history=history, latest=False)
    print("result=<private>", file=sys.stderr)
    return result


def pick_from_menu(title: str, rows: list[tuple[str, str]]) -> str:
    """Print a numbered menu to stderr and return the selected key.


    Parameters: title - heading; rows - keys and displayed labels.
    Returns: selected key or empty text on cancellation.
    """
    print("title=<heading> rows=<private>", file=sys.stderr)
    if not rows:
        print("result=<private>", file=sys.stderr)
        return ""
    print(title, file=sys.stderr)
    for index, (_key, label) in enumerate(rows, start=1):
        print(f"  {index}. {label}", file=sys.stderr)
    print("Select a number (Enter to cancel): ", end="", file=sys.stderr, flush=True)
    try:
        number = int(sys.stdin.readline().strip())
    except (ValueError, EOFError, KeyboardInterrupt):
        number = None
    index = _cline_history_request("position", number=number if number is not None and
                                   0 <= number <= sys.maxsize else None, count=len(rows))
    result = rows[index][0] if index is not None else ""
    print("result=<private>", file=sys.stderr)
    return result


def cmd_resume_cline(args) -> int:
    """Resume a Cline session for the current repo via an instant history menu.

    Cline's own ``history`` TUI cannot be scoped to a single workspace, so with
    no prompt/``--id`` on a TTY ``clr`` shows a numbered menu of this repo's
    sessions and resumes the chosen one with ``cline --id``. An explicit
    ``--id`` or prompt bypasses the menu. Use ``clra`` for the all-repos picker.

    Parameters: args - parsed resume options.
    Returns: launch status or cancellation code.
    """
    print("args=<resume options>", file=sys.stderr)
    project_path = resolve_project_root()
    prompt = "" if not args.prompt and sys.stdin.isatty() else (prompt_from_args_or_stdin(args.prompt) or "")
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        status = 0
        print(status, file=sys.stderr)
        return status
    if prompt:
        if (getattr(args, "goal", False) or supergoal_requested) and not getattr(args, "no_goal", False):
            prompt = prefix_goal(prompt)
        research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
        if research:
            search_target = supergoal_repo or "the default repository"
            prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    session_id = args.session_id
    if not session_id and not prompt and sys.stdin.isatty():
        sessions = cline_project_sessions(project_path)
        if not sessions:
            print(
                "clr found no Cline session for this repo; pass --id <session-id> or use clra for all repos.",
                file=sys.stderr,
            )
            status = 2
            print(status, file=sys.stderr)
            return status
        rows = [tuple(row) for row in _cline_history_request("rows", entries=sessions)]
        session_id = pick_from_menu(
            f"Cline sessions for {human_project_name(project_path)}:", rows
        )
        if not session_id:
            status = 0
            print(status, file=sys.stderr)
            return status
    elif not session_id:
        session_id = latest_cline_session_id(project_path)
    if not session_id:
        print("clr found no Cline session for this repo; pass --id <session-id>.", file=sys.stderr)
        status = 2
        print(status, file=sys.stderr)
        return status
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    status = launch_agent(
        "cline",
        prompt,
        resume=True,
        reasoning_effort=args.reasoning_effort,
        model=args.model or None,
        session_id=session_id,
        no_skills=getattr(args, "no_skills", False),
    )
    print(status, file=sys.stderr)
    return status


def cmd_resume_cline_all(args) -> int:
    """Open Cline's native history menu across every repo (instant TUI).

    ``cline history`` lists all workspaces and offers Enter-to-resume, which is
    exactly the all-repos picker, so ``clra`` simply hands off to it.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    project_path = resolve_project_root()
    project_name = human_project_name(project_path)
    with locked_state() as state:
        instance = active_project_instance_number(state, project_path, "cline")
    env = agent_metadata_env("cline", project_path, project_name, instance)
    command = [AGENT_TYPES["cline"]["command"], *runtime_selector_args("cline", getattr(args, "model", None), getattr(args, "reasoning_effort", None)), "history"]
    exec_agent_command("cline", project_path, env, command)
    _selector_result = 127
    print(_selector_result, file=sys.stderr)
    return _selector_result


def cmd_resume_codex(args) -> int:
    """Resume a codex session.

    If no prompt is provided and stdin is a TTY, codex will show its own
    interactive session picker (no args → codex resume).
    If a prompt IS provided it's passed as-is to `codex resume <prompt>`.

    The runtime ``kind`` is carried on ``args`` (``set_defaults(kind=...)``) so
    the NVIDIA ``nr`` front-end reuses the exact same picker/prompt/``/goal``
    handling as ``cr`` against the isolated ``nvidia`` launcher.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    kind = getattr(args, "kind", "codex")
    try:
        apply_codex_instance_arg(args)
    except CodexInstanceError as exc:
        append_log(f"codex instance select failed: {exc}")
        print(f"acc: {exc}", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    resume_all = getattr(args, "resume_all", False)
    project_path = (
        resolve_project_root() if resume_all else resolve_resume_project_root()
    )

    # When no args given on a TTY, let codex show its own session picker.
    if not args.prompt and sys.stdin.isatty():
        prompt = ""
    else:
        prompt = prompt_from_args_or_stdin(args.prompt) or ""

    supergoal_repo, supergoal_requested = _supergoal_args(args)
    research = fetch_supergoal_research(supergoal_repo) if prompt and supergoal_requested else ""
    if not prompt and supergoal_requested:
        print(research)
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if not prompt:
        _selector_result = launch_agent(
            kind,
            "",
            resume=True,
            resume_all=resume_all,
            reasoning_effort=args.reasoning_effort,
            model=getattr(args, "model", None) or None,
            no_skills=getattr(args, "no_skills", False),
        )
        print(_selector_result, file=sys.stderr)
        return _selector_result

    if should_prefix_goal(args, supergoal_requested):
        prompt = prefix_goal(prompt)
    if research:
        search_target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))

    _selector_result = launch_agent(
        kind,
        prompt,
        resume=True,
        resume_all=resume_all,
        reasoning_effort=args.reasoning_effort,
        model=getattr(args, "model", None) or None,
        no_skills=getattr(args, "no_skills", False),
    )
    print(_selector_result, file=sys.stderr)
    return _selector_result


def cmd_resume_claude(args) -> int:
    """Resume a Claude Code session with optional ACC prompt conventions.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    project_path = resolve_project_root()
    prompt = "" if not args.prompt and sys.stdin.isatty() else (prompt_from_args_or_stdin(args.prompt) or "")
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        return 0
    if prompt:
        if (getattr(args, "goal", False) or supergoal_requested) and not getattr(args, "no_goal", False):
            prompt = prefix_goal(prompt)
        research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
        if research:
            search_target = supergoal_repo or "the default repository"
            prompt = f"{prompt}\n\nSearch results for `{search_target}`:\n{research}\n"
    supergoal_repo, supergoal_requested = _supergoal_args(args)
    if not prompt and supergoal_requested:
        print(fetch_supergoal_research(supergoal_repo))
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if not prompt:
        _selector_result = launch_agent(
            "claude",
            "",
            resume=True,
            reasoning_effort=args.reasoning_effort,
            model=getattr(args, "model", None) or None,
            no_skills=getattr(args, "no_skills", False),
        )
        print(_selector_result, file=sys.stderr)
        return _selector_result
    if should_prefix_goal(args, supergoal_requested):
        prompt = prefix_goal(prompt)
    if getattr(args, "recursive", False):
        prompt = f"/loop {prompt}"
    research = fetch_supergoal_research(supergoal_repo) if supergoal_requested else ""
    if research:
        target = supergoal_repo or "the default repository"
        prompt = f"{prompt}\n\nSearch results for `{target}`:\n{research}\n"
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    _selector_result = launch_agent(
        "claude",
        prompt,
        resume=True,
        reasoning_effort=args.reasoning_effort,
        model=getattr(args, "model", None) or None,
        no_skills=getattr(args, "no_skills", False),
    )
    print(_selector_result, file=sys.stderr)
    return _selector_result


def claude_all_sessions(limit: int = 40) -> list[dict]:
    """Scan ``~/.claude/projects`` for the most recent sessions across all repos.

    Claude's native ``--resume`` picker is scoped to the current project, so the
    cross-repo ``ccra`` menu reads each transcript's ``cwd`` and a short label
    directly from disk. Only the newest ``limit`` files (by mtime) are inspected
    to keep the scan fast.

    Parameters: limit - maximum number of recent transcripts to inspect.
    Returns: newest first session summaries across projects.
    """
    print(f"limit={limit}", file=sys.stderr)
    sessions = acc_native.call(None, "runtime_recovery", action="claude_sessions",
                               home=str(Path.home()), limit=limit)
    print("sessions=<redacted>", file=sys.stderr)
    return sessions


def cmd_resume_claude_all(args) -> int:
    """Resume a Claude Code session from any repo via a cross-project menu.

    Claude's ``--resume`` picker only shows the current project, so ``ccra``
    scans every repo's transcripts, lets the user pick, then launches
    ``claude --resume <id>`` from that session's directory.

    Parameters: args - parsed frontend options.
    Returns: runtime status code, including validation or cancellation results.
    """
    print(f"args={args}", file=sys.stderr)
    if not sys.stdin.isatty():
        print("ccra needs an interactive terminal.", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    sessions = claude_all_sessions()
    if not sessions:
        print("ccra found no Claude sessions.", file=sys.stderr)
        _selector_result = 2
        print(_selector_result, file=sys.stderr)
        return _selector_result
    rows = []
    for entry in sessions:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry["mtime"]))
        project = human_project_name(entry["cwd"])
        rows.append(
            (
                f"{entry['session_id']}\t{entry['cwd']}",
                f"{when}  [{project}]  {entry['label'][:60]}",
            )
        )
    selected = pick_from_menu("Claude sessions (all repos):", rows)
    if not selected:
        _selector_result = 0
        print(_selector_result, file=sys.stderr)
        return _selector_result
    session_id, _, cwd = selected.partition("\t")
    project_path = resolve_project_root(cwd)
    project_name = human_project_name(project_path)
    with locked_state() as state:
        instance = active_project_instance_number(state, project_path, "claude")
    env = agent_metadata_env("claude", project_path, project_name, instance)
    command = [AGENT_TYPES["claude"]["command"], *runtime_selector_args("claude", getattr(args, "model", None), getattr(args, "reasoning_effort", None)), "--resume", session_id]
    exec_agent_command("claude", project_path, env, command)
    _selector_result = 127
    print(_selector_result, file=sys.stderr)
    return _selector_result
