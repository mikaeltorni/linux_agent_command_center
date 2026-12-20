"""tracker_sessions.py — interactive transfer pickers, session browser and tmux wrap/interrupt guards.
"""
from __future__ import annotations

import json
import os
import select
import shlex
import shutil
import subprocess
import sys
import termios
import time
import tty
import uuid
from html import escape
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from rate_limit_timer import gradient_rgb



@log_call(logger)
def browse_sessions_interactive(
    rows: list[dict[str, Any]],
    attach_fn: Callable[[str], int] | None = None,
    overlay_attach_fn: Callable[[str], int] | None = None,
    transfer_fn: Callable[[str], int] | None = None,
) -> int:
    """Browse recorded sessions and attach or transfer the selected session.

    Uses a zenity overlay when launched without a TTY (Super+S hotkey path),
    and falls back to an in-terminal arrow-key browser on interactive shells.

    Args:
        rows: Registry entries to display.
        attach_fn: Interactive attach callback.
        overlay_attach_fn: Non-TTY/GUI attach callback.
        transfer_fn: Optional callback invoked by ``t`` for the selected row.

    Returns:
        The selected callback's status, or zero when the browser is cancelled.
    """
    ensure_gui_session_env()
    if not rows:
        if gui_overlay_available():
            zenity_info("No agent sessions recorded yet.\n\nLaunch an agent with ca/cca/qa/ga/oa/na first.")
        else:
            print("No agent sessions recorded yet.")
        return 0
    if not sys.stdin.isatty():
        if gui_overlay_available():
            session_id = pick_session_zenity(rows)
            if not session_id:
                return 0
            attach = overlay_attach_fn or attach_session_in_new_terminal
            return attach(session_id)
        for entry in rows:
            print(format_plain_row(entry))
        return 0
    _prepare_terminal_menu()
    attach = attach_fn or attach_session
    index = 0
    while True:
        sys.stdout.write("\033[2J\033[H")
        print("Agent sessions (↑/↓, Enter attach, t transfer, q quit)")
        print()
        for offset, entry in enumerate(rows):
            marker = ">" if offset == index else " "
            print(f"{marker} {format_display_row(entry)}")
        sys.stdout.flush()
        try:
            key = _read_key()
        except KeyboardInterrupt:
            print()
            return 0
        if not key:
            logger.warning("session browser input closed")
            return 0
        if key in {"q", "Q", "\x1b"}:
            print()
            return 0
        if key in {"\n", "\r"}:
            print()
            return attach(str(rows[index].get("id") or ""))
        if key in {"t", "T"} and transfer_fn is not None:
            print()
            return transfer_fn(str(rows[index].get("id") or ""))
        if key in {"\x1b[A", "k"}:
            index = (index - 1) % len(rows)
        elif key in {"\x1b[B", "j"}:
            index = (index + 1) % len(rows)


@log_call(logger)
def wrap_launch_in_tmux(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    env: dict[str, str],
    command: list[str],
    summary: str,
    tracker_executable: str,
    copy_prompt: str = "",
    pre_launch_runtime_session_id: str = "",
    log_fn: Callable[[str], None] | None = None,
    root: Path | None = None,
) -> int:
    """Create a detached tmux session for an agent launch and attach to it.

    Thin wrapper delegating to _wrap_launch_in_tmux_impl.
    Parameters: kind, project_path, project_name, env, command, summary, tracker_executable, copy_prompt, pre_launch_runtime_session_id, log_fn, root.
    Returns: the _wrap_launch_in_tmux_impl result.
    """
    print(f"kind={kind}, project_path={project_path}, project_name={project_name}, env={env}, command={command}, summary={summary}, tracker_executable={tracker_executable}, copy_prompt={copy_prompt}, pre_launch_runtime_session_id={pre_launch_runtime_session_id}, log_fn={log_fn}, root={root}", file=sys.stderr)
    _result = _wrap_launch_in_tmux_impl(kind=kind, project_path=project_path, project_name=project_name, env=env, command=command, summary=summary, tracker_executable=tracker_executable, copy_prompt=copy_prompt, pre_launch_runtime_session_id=pre_launch_runtime_session_id, log_fn=log_fn, root=root)
    print(_result, file=sys.stderr)
    return _result

def _wrap_launch_in_tmux_impl(
    *,
    kind: str,
    project_path: str,
    project_name: str,
    env: dict[str, str],
    command: list[str],
    summary: str,
    tracker_executable: str,
    copy_prompt: str = "",
    pre_launch_runtime_session_id: str = "",
    log_fn: Callable[[str], None] | None = None,
    root: Path | None = None,
) -> int:
    """Create a detached tmux session for an agent launch and attach to it.

    Parameters: kind - runtime; project_path - working directory; project_name - display name; env - launch environment; command - native arguments; summary - session title; tracker_executable - dispatcher path; copy_prompt - original prompt; pre_launch_runtime_session_id - previous native id; log_fn - optional logger; root - optional registry root.
    Returns: attach or launch status; successful in-place attachment replaces the process.
    """
    print(f"kind={kind} project_path={project_path} project_name={project_name} "
          f"env={object.__repr__(env)} command={object.__repr__(command)} summary=<redacted> "
          f"tracker_executable={tracker_executable} copy_prompt=<redacted> "
          f"pre_launch_runtime_session_id={pre_launch_runtime_session_id} log_fn={log_fn} root={root}",
          file=sys.stderr)
    _log = log_fn or (lambda _message: None)
    if not shutil.which("tmux"):
        _log("sessions enabled but tmux missing; falling back to direct exec")
        print(2, file=sys.stderr)
        return 2
    session_id = uuid.uuid4().hex
    tmux_name = build_tmux_session_name(kind, session_id)
    while tmux_has_session(tmux_name):
        session_id = uuid.uuid4().hex
        tmux_name = build_tmux_session_name(kind, session_id)
    env = dict(env)
    if kind == "antigravity":
        env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(root or state_dir())
        env["ACC_ANTIGRAVITY_SESSION_ID"] = session_id
    if kind == "vibe":
        env["ACC_VIBE_SESSION_ID"] = session_id
    elif kind == "opencode":
        env["ACC_OPENCODE_SESSION_ID"] = session_id
        if os.environ.get("XDG_DATA_HOME"):
            env.setdefault("XDG_DATA_HOME", os.environ["XDG_DATA_HOME"])
    from agent_workflow_status import session_workflow_path

    env["ACC_WORKFLOW_FILE"] = str(session_workflow_path(session_id, Path(project_path), root))
    logger.info("workflow file assigned session=%s project=%s", session_id, project_path)
    runtime_session_id = _explicit_resume_id(kind, command) if kind in {"cline", "claude", "opencode"} else ""
    if runtime_session_id:
        wrapped_command = command
    else:
        wrapped_command, runtime_session_id = prepare_wrapped_launch_command(kind, command)
    inner = session_exec_argv(
        tracker_executable, kind, project_path, env, wrapped_command
    )
    record_session(
        kind=kind,
        project_path=project_path,
        project_name=project_name,
        summary=summary,
        tmux_name=tmux_name,
        session_id=session_id,
        launch_env=env,
        launch_command=wrapped_command,
        copy_prompt=copy_prompt,
        tracker_executable=tracker_executable,
        runtime_session_id=runtime_session_id,
        pre_launch_runtime_session_id=pre_launch_runtime_session_id,
        root=root,
    )
    _log(f"tmux new-session -d -s {tmux_name} -c {project_path} kind={kind}")
    rc = create_tmux_agent_session(tmux_name, project_path, inner)
    if rc == 0 and not runtime_session_id and kind != "antigravity":
        spawn_detached_runtime_session_id_capture(
            tracker_executable=tracker_executable,
            kind=kind,
            project_path=project_path,
            tmux_name=tmux_name,
        )
    if rc != 0:
        _log(f"tmux new-session failed rc={rc}")
        print(
            f"Failed to create tmux session '{tmux_name}' (exit {rc}).",
            file=sys.stderr,
        )
        print(rc, file=sys.stderr)
        return rc
    transfer_source_tmux = str(env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    if transfer_source_tmux:
        mark_transfer_source_session(transfer_source_tmux, root=root)
    touch_last_opened(session_id, root=root)
    # Same composer as Super+S reopen (pane cwd when live → no worktree on main).
    entry = get_session(session_id, root=root) or {
        "id": session_id,
        "tmux_name": tmux_name,
        "summary": summary,
        "project_path": project_path,
        "kind": kind,
        "runtime_session_id": pre_launch_runtime_session_id,
        "launch_env": env,
    }
    launch_title = session_window_title(entry)
    apply_session_window_title(tmux_name, launch_title)
    if not tmux_has_session(tmux_name):
        print(f"tmux session '{tmux_name}' no longer exists.", file=sys.stderr)
        print(1, file=sys.stderr)
        return 1
    if should_attach_in_new_terminal(
        launch_env=env,
        root=root,
        exclude_tmux_name=tmux_name,
        kind=kind,
    ):
        logger.info(
            "routing attach to new terminal session=%s nested_tmux=%s",
            session_id,
            bool(os.environ.get("TMUX")),
        )
        rc = attach_session_in_new_terminal(
            session_id,
            root=root,
            route_monitor=True,
        )
        if rc != 0:
            logger.warning(
                "new-terminal attach failed session=%s tmux=%s; leaving detached",
                session_id,
                tmux_name,
            )
            print(0, file=sys.stderr)
            return 0
        if not os.environ.get("TMUX"):
            close_launching_kitty_window()
        print(rc, file=sys.stderr)
        return rc
    logger.info("routing in-place attach session=%s tmux=%s", session_id, tmux_name)
    # attach_tmux_session execs; placement and reassert both run in detached
    # children that must be scheduled before this process is replaced.
    place_current_window_for_project(project_path, launch_env=env)
    spawn_detached_title_reassert(session_id, tracker_executable=tracker_executable)
    result = attach_tmux_session(tmux_name, window_title=launch_title)
    print(result, file=sys.stderr)
    return result


def install_interrupt_guard() -> None:
    """Route physical Ctrl+C in wrapped panes through the turn check.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    # Root bindings are server-wide. Preserve any user binding outside ACC.
    existing = subprocess.run(
        ["tmux", "list-keys", "-T", "root", "C-c"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    if "tracker_sessions.py" not in existing:
        fallback = existing.split(maxsplit=4)[4] if existing else "send-keys C-c"
        wrapped = "#{&&:#{m:acc-*,#{session_name}},#{m:*session-exec --kind *,#{pane_start_command}}}"
        helper = shlex.join([sys.executable, str(Path(__file__).resolve())])
        check = f"{helper} #{{pane_id}} #{{pane_pid}} #{{q:session_name}} >/dev/null 2>&1"
        subprocess.run(
            ["tmux", "bind-key", "-n", "C-c", "if-shell", "-F", wrapped,
             f"if-shell {shlex.quote(check)} 'send-keys C-c'", fallback],
            check=False,
        )
    print(None, file=sys.stderr)


def published_turn_active(session: str) -> bool:
    """Check recent tracker evidence for a turn without a visible spinner.
    Parameters: session - ACC tmux name.
    Returns: whether the session has an active turn.
    """
    print(f"session={session}")
    snapshot = state_dir() / "agent_status_snapshot.json"
    active = False
    try:
        if time.time() - snapshot.stat().st_mtime < 5:
            row = json.loads(snapshot.read_text())["by_tmux"][session]
            active = row.get("phase") in {"RUNNING", "ATTN"} and (
                row.get("active_turn") is True or row.get("run_active") is True
            )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    print(active)
    return active


def interrupt_allowed(pane: str, pid: int, session: str) -> bool:
    """Allow one interrupt during a live turn and normal input after agent exit.
    Parameters: pane - tmux pane ID, pid - persistent shell PID, session - ACC tmux name.
    Returns: whether tmux should deliver Ctrl+C.
    """
    print(f"pane={pane} pid={pid} session={session}")
    from agent_phase_resolve import pane_turn_in_progress

    # The persistent wrapper execs bash -l after the CLI exits. tmux retains
    # pane_start_command across exec, so check the current argv as well.
    argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    if len(argv) < 3 or argv[1] != b"-lc" or b"session-exec --kind " not in argv[2]:
        print(True)
        return True
    last = subprocess.check_output(
        ["tmux", "show-options", "-pqv", "-t", pane, "@acc_interrupt_ns"], text=True
    ).strip()
    now = time.monotonic_ns()
    # Spinners and the published turn can both lag the first interrupt.
    if last.isdecimal() and now - int(last) < 1_500_000_000:
        print(False)
        return False
    screen = subprocess.check_output(["tmux", "capture-pane", "-pJ", "-t", pane], text=True)
    active = pane_turn_in_progress(screen) or published_turn_active(session)
    if active:
        subprocess.run(
            ["tmux", "set-option", "-p", "-t", pane, "@acc_interrupt_ns", str(now)],
            check=True,
        )
    print(active)
    return active
