"""codex-agent-tracker — cline session resume commands.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path




def latest_cline_session_id(project_path: str, *, env: dict[str, str] | None = None) -> str:
    """Return the newest Cline session id for a project from ``cline history``.

    Parameters: project_path - resolved project root used to filter history;
        env - prepared history environment, or None to inherit the current environment.
    Returns: the newest matching native id, or an empty string when unavailable.
    """
    print(f"project_path={project_path} env={object.__repr__(env)}", file=sys.stderr)
    try:
        result = subprocess.run(
            [AGENT_TYPES["cline"]["command"], "history", "--json"],
            cwd=project_path,
            env=env if env is not None else cline_clean_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
            check=False,
        )
        entries = json.loads(result.stdout or "[]") if result.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        append_log(f"Cline history lookup failed: {exc}")
        print("", file=sys.stderr)
        return ""
    wanted = str(Path(project_path).resolve())
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        root = entry.get("workspaceRoot") or entry.get("cwd") or ""
        try:
            matches = str(Path(str(root)).resolve()) == wanted
        except OSError:
            matches = str(root) == project_path
        session_id = str(entry.get("sessionId") or "")
        if matches and session_id:
            print(session_id, file=sys.stderr)
            return session_id
    print("", file=sys.stderr)
    return ""


def _strip_cline_prompt(text: str) -> str:
    """Strip Cline's ``<user_input>`` wrapper from a stored first prompt."""
    text = (text or "").strip()
    match = re.match(r"<user_input[^>]*>(.*)</user_input>", text, re.DOTALL)
    if match:
        text = match.group(1).strip()
    return " ".join(text.split())


def cline_project_sessions(project_path: str) -> list[dict]:
    """Return Cline history entries for one project, newest first.

    ``cline history`` lists every workspace with no cwd filter, so the
    repo-scoped ``clr`` menu filters the JSON output by ``workspaceRoot``.
    """
    try:
        result = subprocess.run(
            [AGENT_TYPES["cline"]["command"], "history", "--json", "--limit", "200"],
            cwd=project_path,
            env=cline_clean_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
            check=False,
        )
        entries = json.loads(result.stdout or "[]") if result.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        append_log(f"Cline history lookup failed: {exc}")
        return []
    wanted = str(Path(project_path).resolve())
    matched = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict) or not entry.get("sessionId"):
            continue
        root = entry.get("workspaceRoot") or entry.get("cwd") or ""
        try:
            same = str(Path(str(root)).resolve()) == wanted
        except OSError:
            same = str(root) == project_path
        if same:
            matched.append(entry)
    matched.sort(key=lambda item: str(item.get("updatedAt") or ""), reverse=True)
    return matched


def pick_from_menu(title: str, rows: list[tuple[str, str]]) -> str:
    """Print a numbered menu to stderr and return the selected key.

    Args:
        title: Heading shown above the menu.
        rows: ``(key, label)`` pairs; the label is displayed, the key returned.

    Returns:
        The chosen key, or ``""`` when the user cancels with empty input or EOF.
    """
    if not rows:
        return ""
    print(title, file=sys.stderr)
    for index, (_key, label) in enumerate(rows, start=1):
        print(f"  {index}. {label}", file=sys.stderr)
    print("Select a number (Enter to cancel): ", end="", file=sys.stderr, flush=True)
    try:
        choice = sys.stdin.readline().strip()
    except (EOFError, KeyboardInterrupt):
        return ""
    if not choice:
        return ""
    try:
        position = int(choice)
    except ValueError:
        return ""
    if 1 <= position <= len(rows):
        return rows[position - 1][0]
    return ""


def cmd_resume_cline(args) -> int:
    """Resume a Cline session for the current repo via an instant history menu.

    Cline's own ``history`` TUI cannot be scoped to a single workspace, so with
    no prompt/``--id`` on a TTY ``clr`` shows a numbered menu of this repo's
    sessions and resumes the chosen one with ``cline --id``. An explicit
    ``--id`` or prompt bypasses the menu. Use ``clra`` for the all-repos picker.
    """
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
    session_id = args.session_id
    if not session_id and not prompt and sys.stdin.isatty():
        sessions = cline_project_sessions(project_path)
        if not sessions:
            print(
                "clr found no Cline session for this repo; pass --id <session-id> or use clra for all repos.",
                file=sys.stderr,
            )
            return 2
        rows = []
        for entry in sessions:
            label = _strip_cline_prompt(entry.get("prompt", "")) or "(no prompt)"
            stamp = str(entry.get("updatedAt") or "")[:16].replace("T", " ")
            rows.append((str(entry["sessionId"]), f"{stamp}  {label[:70]}"))
        session_id = pick_from_menu(
            f"Cline sessions for {human_project_name(project_path)}:", rows
        )
        if not session_id:
            return 0
    elif not session_id:
        session_id = latest_cline_session_id(project_path)
    if not session_id:
        print("clr found no Cline session for this repo; pass --id <session-id>.", file=sys.stderr)
        return 2
    prompt = apply_night_mode_prompt(prompt, getattr(args, "night_mode", False))
    return launch_agent(
        "cline",
        prompt,
        resume=True,
        reasoning_effort=args.reasoning_effort,
        model=args.model or None,
        session_id=session_id,
        no_skills=getattr(args, "no_skills", False),
    )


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


def _claude_user_text(obj: dict) -> str:
    """Extract a plain first-prompt label from a Claude transcript ``user`` line.
    Parameters: obj - decoded user event.
    Returns: normalized first text or empty text for command wrappers.
    """
    print("obj=<event>", file=sys.stderr)
    message = obj.get("message") or {}
    content = message.get("content")
    text = ""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                text = part.get("text", "")
                break
    text = text.strip()
    if text.startswith("<"):  # skip slash-command / caveat wrappers
        print("text=<redacted>", file=sys.stderr)
        return ""
    print("text=<redacted>", file=sys.stderr)
    return " ".join(text.split())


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
    root = Path.home() / ".claude" / "projects"
    files = []
    for path in root.glob("*/*.jsonl"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    files.sort(reverse=True)
    sessions = []
    for mtime, path in files[:limit]:
        cwd = ""
        label = ""
        session_id = path.stem
        try:
            with path.open() as handle:
                for _ in range(80):
                    line = handle.readline()
                    if not line:
                        break
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    cwd = cwd or obj.get("cwd") or ""
                    if obj.get("type") == "summary" and not label:
                        label = str(obj.get("summary") or "")
                    if obj.get("type") == "user" and not label:
                        label = _claude_user_text(obj)
                    if cwd and label:
                        break
        except OSError:
            continue
        sessions.append(
            {
                "session_id": session_id,
                "cwd": cwd or str(Path.home()),
                "label": label or "(no summary)",
                "mtime": mtime,
            }
        )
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
