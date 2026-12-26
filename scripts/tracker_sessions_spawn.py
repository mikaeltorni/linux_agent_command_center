"""tracker_sessions.py — terminal spawning for restore flows and boot prompt submission.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from acc_workspace_placement import (
    current_window_id,
    current_window_wm_class,
    default_placement_monitor,
    place_terminal_process,
    resolve_project_placement,
    schedule_terminal_placement,
    schedule_window_placement,
)
from acc_window_icons import ensure_provider_window_icon, window_can_attach_in_place




@log_call(logger)
def spawn_terminal_with_command(
    shell_command: str,
    *,
    title: str = "ACC Agent Session",
    kind: str = "",
    project_path: str = "",
    launch_env: dict[str, str] | None = None,
    close_on_child_exit: bool = False,
    saved_monitor: int | None = None,
    hidden_startup_session_id: str = "",
    saved_position: bool = False,
) -> int:
    """Open a provider terminal on its assigned project workspace.

    Parameters: shell_command - shell script; title - initial title; kind - provider;
        project_path - working directory; launch_env - saved launch settings;
        close_on_child_exit - close temporary terminal; saved_monitor - remembered screen;
        hidden_startup_session_id - login identity; saved_position - whether to restore geometry.
    Returns: 0 if a terminal stayed open or 1 on failure.
    """
    print(f"shell_command=<redacted> title=<redacted> kind={kind} project_path={project_path} "
          f"launch_env=<redacted> close_on_child_exit={close_on_child_exit} saved_monitor={saved_monitor} "
          f"hidden_startup_session_id={hidden_startup_session_id} saved_position={saved_position}", file=sys.stderr)
    _result = _spawn_terminal_with_command_impl(shell_command, title=title, kind=kind, project_path=project_path, launch_env=launch_env, close_on_child_exit=close_on_child_exit, saved_monitor=saved_monitor, hidden_startup_session_id=hidden_startup_session_id, saved_position=saved_position)
    print(_result, file=sys.stderr)
    return _result

def _open_terminal_stderr_sink() -> Any:
    """Open an unlinked regular file to capture a foreground terminal's startup stderr.

    Parameters: none.
    Returns: a binary read/write temporary file, or None when unavailable.
    """
    print("parameters=none", file=sys.stderr)
    try:
        sink = tempfile.TemporaryFile(mode="w+b")
    except OSError:
        sink = None
    print(sink, file=sys.stderr)
    return sink


def _close_terminal_stderr_sink(sink: Any) -> None:
    """Close the parent's handle to a terminal stderr sink without affecting a live child.

    Parameters: sink - temporary file returned by _open_terminal_stderr_sink, or None.
    Returns: None.
    """
    print(f"sink={sink}", file=sys.stderr)
    if sink is not None:
        try:
            sink.close()
        except (OSError, ValueError):
            pass
    print(None, file=sys.stderr)


def _read_terminal_stderr_sink(sink: Any, process: object) -> str:
    """Read diagnostic stderr from a temporary file sink or a process stderr fallback.

    Parameters: sink - temporary file sink passed to Popen, or None; process - exited process.
    Returns: decoded stderr text, or an empty string when none was captured.
    """
    print(f"sink={sink} process={process}", file=sys.stderr)
    text = ""
    if sink is not None:
        try:
            sink.flush()
            sink.seek(0)
            payload = sink.read()
        except (OSError, ValueError):
            payload = b""
        text = payload.decode("utf-8", "replace").strip() if isinstance(payload, bytes) else str(payload or "").strip()
    if not text:
        text = _terminal_stderr_text(process)
    print(text, file=sys.stderr)
    return text


def _build_terminal_launchers(
    script: str,
    window_title: str,
    kind: str,
    *,
    close_on_child_exit: bool,
    hidden_startup_session_id: str,
) -> list[list[str]]:
    """Build candidate terminal emulator command lines in preference order.

    Parameters: script - login shell snippet; window_title - sanitized window title;
        kind - provider kind for Kitty class selection; close_on_child_exit - close Kitty
        when the child exits; hidden_startup_session_id - hidden login session id, if any.
    Returns: ordered list of candidate terminal argv lists.
    """
    print(
        f"script=<redacted> window_title=<redacted> kind={kind} "
        f"close_on_child_exit={close_on_child_exit} hidden_startup_session_id={hidden_startup_session_id}",
        file=sys.stderr,
    )
    launchers: list[list[str]] = []
    if shutil.which("kitty"):
        wm_class = ensure_provider_window_icon(kind)
        class_args = ["--class", wm_class] if wm_class else []
        hidden_args = (
            ["--start-as=minimized", "--name", f"acc-hidden-startup:{hidden_startup_session_id}"]
            if hidden_startup_session_id
            else []
        )
        close_args = ["--override", "close_on_child_death=yes"] if close_on_child_exit else []
        launchers.append(
            [
                "kitty",
                *class_args,
                *hidden_args,
                *close_args,
                "bash",
                "-lc",
                # Initialize without --title, which freezes the OS title.
                f"printf '\\033]2;%s\\007' {shlex.quote(window_title)}; {script}",
            ]
        )
    if not hidden_startup_session_id:
        if shutil.which("gnome-terminal"):
            launchers.append(["gnome-terminal", f"--title={window_title}", "--", "bash", "-lc", script])
        if shutil.which("konsole"):
            launchers.append(["konsole", "-p", f"tabtitle={window_title}", "-e", "bash", "-lc", script])
        if shutil.which("xterm"):
            launchers.append(["xterm", "-title", window_title, "-e", "bash", "-lc", script])
    print(f"launchers={len(launchers)}", file=sys.stderr)
    return launchers


def _launch_terminal_candidate(
    command: list[str],
    *,
    workspace: int | None,
    monitor: int | None,
    tile: str | None,
    startup_restore: bool,
    hidden_startup_session_id: str,
    saved_position: bool,
) -> bool:
    """Spawn one terminal candidate, verify it stays alive, and apply window placement.

    Parameters: command - emulator argv; workspace - target 1-based workspace; monitor - target
        1-based display; tile - optional half-tile mode; startup_restore - Notes login restore
        mode; hidden_startup_session_id - hidden login session id; saved_position - whether
        the AFK watcher restores the exact saved geometry.
    Returns: True when this terminal stayed up and placement was handled, else False.
    """
    print(
        f"command={command[0] if command else ''} workspace={workspace} monitor={monitor} "
        f"tile={tile} startup_restore={startup_restore} "
        f"hidden_startup_session_id={hidden_startup_session_id} saved_position={saved_position}",
        file=sys.stderr,
    )
    name = Path(command[0]).name
    capture_stderr = name in _FOREGROUND_TERMINAL_NAMES
    stderr_sink = _open_terminal_stderr_sink() if capture_stderr else None
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=stderr_sink if stderr_sink is not None else subprocess.DEVNULL,
            start_new_session=True,
            env={key: value for key, value in os.environ.items() if key != "KBW_STARTUP_RESTORE"},
        )
    except OSError as exc:
        _close_terminal_stderr_sink(stderr_sink)
        print("terminal launch failed cmd=%s error=%s" % (command[0], exc), file=sys.stderr)
        print(False, file=sys.stderr)
        return False

    if capture_stderr and _foreground_terminal_exited(process, _TERMINAL_STARTUP_GRACE_SECONDS):
        detail = _read_terminal_stderr_sink(stderr_sink, process)
        _close_terminal_stderr_sink(stderr_sink)
        print("terminal exited before mapping a window cmd=%s detail=%s" % (command[0], detail), file=sys.stderr)
        print(False, file=sys.stderr)
        return False

    pid = int(getattr(process, "pid", 0) or 0)
    if startup_restore:
        ready_windows: list[str] = []
        hidden_options = {"include_minimized": True} if hidden_startup_session_id else {}
        place_terminal_process(
            pid,
            workspace=workspace,
            monitor=monitor,
            tile=tile if not hidden_startup_session_id and not saved_position else None,
            ready_windows=ready_windows,
            **hidden_options,
        )
        poll = getattr(process, "poll", None)
        if capture_stderr and callable(poll) and poll() is not None:
            detail = _read_terminal_stderr_sink(stderr_sink, process)
            _close_terminal_stderr_sink(stderr_sink)
            print("terminal exited during startup placement cmd=%s detail=%s" % (command[0], detail), file=sys.stderr)
            print(False, file=sys.stderr)
            return False
        _close_terminal_stderr_sink(stderr_sink)
        # The AFK watcher returns saved positions, so keep them out of the Notes grid.
        print("ACC_STARTUP_READY_WINDOWS=" + ("" if saved_position else " ".join(ready_windows)))
    else:
        _close_terminal_stderr_sink(stderr_sink)
        if pid:
            schedule_terminal_placement(pid, workspace=workspace, monitor=monitor, tile=tile)
    print(True, file=sys.stderr)
    return True


def _resolve_spawn_placement(
    project_path: str,
    launch_env: dict[str, str] | None,
    saved_monitor: int | None,
    startup_restore: bool,
) -> tuple[int | None, int | None, str | None, bool]:
    """Resolve target workspace, monitor, and tile for a spawned session terminal.

    Parameters: project_path - project or worktree path; launch_env - persisted Notes/transfer
        linkage; saved_monitor - remembered connected display; startup_restore - Notes login mode.
    Returns: (workspace, monitor, tile, ok) where ok is False when startup restore has no valid monitor.
    """
    print(
        f"project_path={project_path} launch_env=<redacted> "
        f"saved_monitor={saved_monitor} startup_restore={startup_restore}",
        file=sys.stderr,
    )
    placement = resolve_project_placement(project_path, launch_env=launch_env) if project_path else None
    workspace = placement.workspace if placement else None
    if workspace is None:
        workspace = _transfer_source_workspace(launch_env)
    monitor = saved_monitor if saved_monitor is not None else default_placement_monitor(placement.monitor if placement else None)
    # A remembered display wins, even monitor 1. Only guessed displays avoid it.
    if startup_restore and saved_monitor is None:
        monitor = startup_restore_monitor(monitor)
        if monitor is None:
            print("startup restore skipped: no connected monitor other than monitor 1", file=sys.stderr)
            result = (workspace, None, placement.tile if placement else None, False)
            print(result, file=sys.stderr)
            return result
    result = (workspace, monitor, placement.tile if placement else None, True)
    print(result, file=sys.stderr)
    return result


def _spawn_terminal_with_command_impl(
    shell_command: str,
    *,
    title: str = "ACC Agent Session",
    kind: str = "",
    project_path: str = "",
    launch_env: dict[str, str] | None = None,
    close_on_child_exit: bool = False,
    saved_monitor: int | None = None,
    hidden_startup_session_id: str = "",
    saved_position: bool = False,
) -> int:
    """Open a provider terminal on its assigned project workspace.

    Foreground terminals capture startup stderr in an unlinked temporary file
    so closing the parent handle after the grace window never triggers
    BrokenPipeError or SIGPIPE in a slow-starting terminal.

    Parameters: shell_command - login shell command; title - initial window title;
        kind - provider kind for Kitty class; project_path - project or worktree path;
        launch_env - persisted Notes linkage; close_on_child_exit - close temporary Kitty
        on child exit; saved_monitor - remembered connected display; hidden_startup_session_id -
        saved hidden taskbar identity; saved_position - whether AFK watcher restores geometry.
    Returns: 0 when a terminal process stayed up, otherwise 1.
    """
    print(
        f"shell_command=<redacted> title=<redacted> kind={kind} "
        f"project_path={project_path} launch_env=<redacted> "
        f"close_on_child_exit={close_on_child_exit} saved_monitor={saved_monitor} "
        f"hidden_startup_session_id={hidden_startup_session_id} saved_position={saved_position}"
    )
    ensure_gui_session_env()
    window_title = _sanitize_window_title(title, max_length=200) if title else "ACC Agent Session"
    script = f"export PATH=\"$HOME/.local/bin:/usr/bin:/bin\"; {shell_command}"
    startup_restore = _notes_startup_restore_requested()
    workspace, monitor, tile, placement_ok = _resolve_spawn_placement(
        project_path, launch_env, saved_monitor, startup_restore
    )
    if not placement_ok:
        print(1)
        return 1
    launchers = _build_terminal_launchers(
        script,
        window_title,
        kind,
        close_on_child_exit=close_on_child_exit,
        hidden_startup_session_id=hidden_startup_session_id,
    )
    if hidden_startup_session_id and not launchers:
        print("startup restore skipped: Kitty is unavailable for a hidden session", file=sys.stderr)
        print(1)
        return 1
    for command in launchers:
        if _launch_terminal_candidate(
            command,
            workspace=workspace,
            monitor=monitor,
            tile=tile,
            startup_restore=startup_restore,
            hidden_startup_session_id=hidden_startup_session_id,
            saved_position=saved_position,
        ):
            print(0)
            return 0
    if startup_restore:
        print("No terminal emulator could open the selected login session.", file=sys.stderr)
    else:
        zenity_error("No terminal emulator found to attach the selected session.")
    print(1)
    return 1


def close_launching_kitty_window() -> bool:
    """Close the source Kitty pane after a raw CLI session moved to a new one.

    The remote-control process is detached because closing the source pane may
    terminate this wrapper and its shell.  Missing Kitty metadata or disabled
    remote control simply leaves the original terminal open.
    """
    window_id = (os.environ.get("KITTY_WINDOW_ID") or "").strip()
    kitty = shutil.which("kitty")
    if not window_id or not kitty:
        return False
    command = [kitty, "@"]
    listen_on = (os.environ.get("KITTY_LISTEN_ON") or "").strip()
    if listen_on:
        command.extend(["--to", listen_on])
    command.extend(["close-window", "--match", f"id:{window_id}"])
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning("source Kitty close failed window_id=%s: %s", window_id, exc)
        return False
    logger.info("scheduled source Kitty close window_id=%s", window_id)
    return True


def _submit_boot_prompt(
    tmux_name: str, prompt: str, *, vibe_interrupted: Callable[[], bool] | None = None,
) -> bool:
    """Submit a continuation after the newly restored detached editor is empty.

    Parameters: tmux_name - exact restored session name; prompt - continuation text;
        vibe_interrupted - optional native interruption check for a Vibe composer.
    Returns: whether tmux delivered the input to the pane.
    """
    print(f"tmux_name={tmux_name} prompt={prompt} vibe_interrupted={vibe_interrupted}", file=sys.stderr)
    target = f"={tmux_name}:0.0"
    deadline = time.monotonic() + (15 if vibe_interrupted is not None else 10)
    submitted = False
    first_pane = None
    try:
        while time.monotonic() < deadline:
            snapshot = subprocess.run(
                ["tmux", "display-message", "-p", "-t", target,
                 "#{pane_id} #{pane_pid} #{session_attached} #{alternate_on}", ";",
                 "capture-pane", "-p", "-t", target],
                capture_output=True, text=True, errors="replace", timeout=2, check=False,
            )
            metadata, _, screen = snapshot.stdout.partition("\n")
            pane = re.fullmatch(r"(%[0-9]+) ([0-9]+) 0 ([01])", metadata)
            if snapshot.returncode or pane is None:
                break
            pane_id, pane_pid, alternate_screen = pane.groups()
            if first_pane is None:
                first_pane = (pane_id, pane_pid)
            elif (pane_id, pane_pid) != first_pane:
                break
            lines = [line.strip() for line in screen.splitlines()[-8:]]
            if vibe_interrupted is None:
                ready = "Ask anything..." in lines or "Plan something..." in lines
            else:
                borders = [index for index, line in enumerate(lines) if line.startswith("─")]
                editor = lines[borders[-2] + 1:borders[-1]] if len(borders) >= 2 else []
                empty_composer = editor[:1] == [">"] and not any(editor[1:])
                ready = alternate_screen == "1" and empty_composer and vibe_interrupted()
            if ready:
                send = " ; ".join((
                    shlex.join(["send-keys", "-t", pane_id, "-l", prompt]),
                    shlex.join(["send-keys", "-t", pane_id, "Enter"]),
                    shlex.join(["display-message", "-p", "submitted"]),
                ))
                guard = (
                    "#{&&:#{==:#{session_attached},0},"
                    f"#{{&&:#{{==:#{{pane_pid}},{pane_pid}}},"
                    "#{&&:#{==:#{pane_dead},0},#{==:#{pane_in_mode},0}}}}"
                )
                if vibe_interrupted is not None:
                    guard = f"#{{&&:{guard},#{{alternate_on}}}}"
                result = subprocess.run(
                    ["tmux", "if-shell", "-F", "-t", pane_id, guard, send],
                    capture_output=True, text=True, timeout=2, check=False,
                )
                submitted = result.returncode == 0 and result.stdout.strip() == "submitted"
                break
            time.sleep(0.5 if vibe_interrupted is not None else 0.2)
    except (OSError, subprocess.TimeoutExpired):
        pass
    print(submitted, file=sys.stderr)
    return submitted


def _prepare_codex_startup_account(
    entry: dict[str, Any], runtime_id: str, root: Path | None,
) -> dict[str, Any] | None:
    """Prepare a restored ChatGPT Codex pane to start on the preferred login.

    Parameters: entry - saved session; runtime_id - resolved native conversation;
        root - optional tracker state directory.
    Returns: launch metadata ready for restore, or None when a switch is unsafe.
    """
    print(f"entry={object.__repr__(entry)} runtime_id={runtime_id} root={root}", file=sys.stderr)
    from codex_accounts import preferred_codex_instance, resolve_instance

    preferred = preferred_codex_instance(root)
    if not preferred:
        print(object.__repr__(entry), file=sys.stderr)
        return entry

    session_id = str(entry["id"])
    try:
        selected = resolve_instance(preferred)
        home = str(selected["home"])
        saved_env = entry.get("launch_env") or {}
        if saved_env.get("CODEX_HOME") == home and saved_env.get("ACC_CODEX_INSTANCE") == str(preferred):
            result = entry
        else:
            result = update_session_codex_home(
                session_id, home=home, instance_id=preferred, root=root, expected_runtime_id=runtime_id,
            )
    except (OSError, ValueError) as exc:
        logger.warning("session login restore could not switch id=%s to CX%s: %s", session_id, preferred, exc)
        print(f"Could not restore Codex session {session_id} on CX{preferred}: {exc}", file=sys.stderr)
        result = None
    print(object.__repr__(result), file=sys.stderr)
    return result


def _can_retry_queued_turn(
    live: bool, replace_live: bool, kind: str, override_id: str, stored_id: str,
) -> bool:
    """Require a live Codex pane and its exact recorded thread for an automatic retry.

    Parameters: live - pane exists; replace_live - respawn requested; kind - provider;
        override_id - validated retarget thread; stored_id - current registry thread.
    Returns: whether this restore can safely continue a pending turn.
    """
    print(f"live={live} replace_live={replace_live} kind={kind} override_id={override_id} "
          f"stored_id={stored_id}", file=sys.stderr)
    result = bool(live and replace_live and kind == "codex" and override_id and override_id == stored_id)
    print(result, file=sys.stderr)
    return result
