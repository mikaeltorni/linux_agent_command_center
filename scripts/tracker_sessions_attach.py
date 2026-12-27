"""tracker_sessions.py — attach/notify/zenity/overlay helpers and startup restore monitor.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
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
from acc_session_monitors import (
    placement_is_settling, read_monitor_layout, remember_session_monitors, returning_position, saved_monitor_target,
)




@log_call(logger)
def attach_tmux_session(
    tmux_name: str,
    window_title: str = "",
    terminal_title_setter: Callable[[str], None] | None = None,
) -> int:
    """Replace the current process with ``tmux attach``.

    Args:
        tmux_name: Existing ACC tmux session to attach.
        window_title: Restored description/Git title for the tmux window.
        terminal_title_setter: Optional outer-terminal title callback used by
            CLI callers that opened a fresh Kitty window for this attach.
    """
    if not shutil.which("tmux"):
        print("tmux is not installed.", file=sys.stderr)
        return 1
    if not tmux_has_session(tmux_name):
        print(f"tmux session '{tmux_name}' no longer exists.", file=sys.stderr)
        return 1
    if window_title:
        set_tmux_window_title(tmux_name, window_title)
        if terminal_title_setter is not None:
            try:
                terminal_title_setter(window_title)
            except Exception as error:  # pragma: no cover - defensive CLI boundary
                logger.warning(
                    "terminal title restore failed session=%s error=%s",
                    tmux_name,
                    error,
                )
    logger.info("attaching tmux session=%s", tmux_name)
    os.execvp("tmux", ["tmux", "attach", "-t", tmux_name])
    return 127


def gui_overlay_available() -> bool:
    """Return whether a graphical session picker (zenity) can run."""
    display = (os.environ.get("DISPLAY") or "").strip()
    return bool(display) and shutil.which("zenity") is not None


def _runtime_user_id() -> str:
    """Return the numeric uid for the current desktop user."""
    return str(os.getuid())


def ensure_gui_session_env() -> None:
    """Populate DISPLAY/DBUS/PATH so hotkey-launched pickers can open.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    home = Path.home()
    local_bin = home / ".local" / "bin"
    path_parts = [str(local_bin), "/usr/local/bin", "/usr/bin", "/bin"]
    existing = os.environ.get("PATH", "")
    for part in path_parts:
        if part not in existing.split(":"):
            existing = f"{part}:{existing}" if existing else part
    os.environ["PATH"] = existing
    os.environ.setdefault("DISPLAY", ":0")
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{_runtime_user_id()}"
    os.environ["XDG_RUNTIME_DIR"] = runtime
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        bus = Path(runtime) / "bus"
        if bus.exists():
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    print(None, file=sys.stderr)


@log_call(logger)
def notify_message(message: str, *, error: bool = False) -> None:
    """Best-effort desktop notification when zenity/overlay feedback is unavailable."""
    if not shutil.which("notify-send"):
        return
    ensure_gui_session_env()
    level = "critical" if error else "info"
    try:
        subprocess.run(
            ["notify-send", f"--urgency={level}", "ACC Agent Sessions", message],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        pass


@log_call(logger)
def show_worktree_list_overlay(text: str) -> None:
    """Show linked worktrees in a zenity text dialog, else print them.

    Args:
        text: Already-formatted repo/worktree rows for the overlay body.
    """
    body = (text or "").strip() or "No linked worktrees."
    if not gui_overlay_available():
        print(body)
        return
    ensure_gui_session_env()
    try:
        subprocess.run(
            [
                "zenity",
                "--text-info",
                "--title=ACC Linked Worktrees",
                "--width=720",
                "--height=360",
            ],
            input=body,
            text=True,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("worktree list overlay failed: %s", exc)
        print(body)


@log_call(logger)
def zenity_info(message: str) -> None:
    """Show a zenity info dialog (hotkey-friendly feedback)."""
    ensure_gui_session_env()
    try:
        subprocess.run(
            ["zenity", "--info", "--title=ACC Agent Sessions", f"--text={message}", "--width=420"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("zenity info failed: %s", exc)
        notify_message(message, error=False)


@log_call(logger)
def zenity_error(message: str) -> None:
    """Show a zenity error dialog."""
    ensure_gui_session_env()
    try:
        subprocess.run(
            ["zenity", "--error", "--title=ACC Agent Sessions", f"--text={message}", "--width=420"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        logger.warning("zenity error failed: %s", exc)
        notify_message(message, error=True)


@log_call(logger)
def pick_session_zenity(rows: list[dict[str, Any]]) -> str:
    """Return the selected session id from a zenity list dialog, or ``""``."""
    ensure_gui_session_env()
    argv = [
        "zenity",
        "--list",
        "--title=ACC Agent Sessions",
        "--text=Select a session to re-open",
        "--width=900",
        "--height=420",
        "--column=id",
        "--hide-column=1",
        "--column=Last opened",
        "--column=Kind",
        "--column=Project",
        "--column=Summary",
        "--column=Status",
    ]
    for entry in rows:
        tmux_name = str(entry.get("tmux_name") or "")
        status = session_status(entry)
        argv.extend(
            [
                str(entry.get("id") or ""),
                format_last_opened(str(entry.get("last_opened_at") or "")),
                str(entry.get("kind") or ""),
                str(entry.get("project_name") or entry.get("project_path") or ""),
                str(entry.get("summary") or ""),
                status,
            ]
        )
    try:
        result = subprocess.run(argv, check=False, capture_output=True, text=True)
    except OSError as exc:
        logger.warning("zenity list failed: %s", exc)
        return ""
    if result.returncode != 0:
        return ""
    return (result.stdout or "").strip().splitlines()[0].strip()


def place_current_window_for_project(
    project_path: str,
    *,
    launch_env: dict[str, str] | None = None,
    saved_monitor: int | None = None,
) -> None:
    """Route an in-place attach to the project's workspace, monitor and tile.

    A command-line launch (``cca``, ``cx``, …) that finds no reason to open a
    new terminal execs ``tmux attach`` inside the window the user typed in.
    Apply the project assignment to that window independently of the desktop
    where the command was issued. An unassigned monitor uses GNOME's primary
    display when it can be read. A saved session monitor takes precedence when
    reopening; running windows are only observed by the tracker.

    Placement is best effort: any failure is logged and the attach continues,
    because landing on the wrong workspace must never cost the user the agent.

    Parameters: project_path - project or worktree used for monitor lookup;
        launch_env - persisted Phrase Automation linkage for exact lookup;
        saved_monitor - remembered connected display for a reopened session.

    Returns: None.
    """
    print(f"project_path={project_path} launch_env={launch_env} saved_monitor={saved_monitor}")
    if not project_path:
        print("in-place placement skipped: launch has no project path", file=sys.stderr)
        print(None)
        return
    try:
        placement = resolve_project_placement(project_path, launch_env=launch_env)
        if not placement and saved_monitor is None:
            print(None)
            return
        schedule_window_placement(
            current_window_id(),
            workspace=placement.workspace,
            monitor=saved_monitor if saved_monitor is not None else default_placement_monitor(placement.monitor),
            tile=placement.tile,
        )
    except OSError as exc:
        print("in-place placement failed project=%s: %s" % (project_path, exc,), file=sys.stderr)
    print(None)


def _transfer_source_workspace(launch_env: Mapping[str, str] | None) -> int | None:
    """Use the source window's X11 desktop when a transferred project has no assignment."""
    source_tmux = str((launch_env or {}).get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "").strip()
    xdotool = shutil.which("xdotool")
    if not source_tmux or not xdotool:
        return None
    for pid, _tty in _tmux_clients_for_session(source_tmux):
        window_id = _environ_from_pid(pid).get("WINDOWID", "").strip()
        if not window_id.isdigit():
            continue
        try:
            result = subprocess.run(
                [xdotool, "get_desktop_for_window", window_id],
                capture_output=True, text=True, check=False, timeout=2,
            )
            if result.returncode == 0:
                desktop = int(result.stdout.strip())
                if desktop >= 0:
                    workspace = desktop + 1
                    logger.info("transfer source workspace tmux=%s workspace=%s", source_tmux, workspace)
                    return workspace
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            logger.warning("transfer source workspace unavailable tmux=%s window=%s error=%s", source_tmux, window_id, exc)
    return None


def settling_session_workspace(feature_key: str) -> int | None:
    """Return the workspace a just-opened session window is moving to.

    Parameters: feature_key - launch key shared by the agent process and its registry row.
    Returns: 1-based destination, or None when the window's live desktop should be used.
    """
    print(f"feature_key={feature_key}", file=sys.stderr)
    workspace = None
    try:
        entry = next((row for row in list_sessions()
                      if feature_key and (row.get("launch_env") or {}).get("ACC_FEATURE_KEY") == feature_key), None)
        if entry and placement_is_settling(entry.get("last_opened_at", "")):
            launch_env = entry.get("launch_env") or {}
            project_path = str(entry.get("project_path") or "")
            # After login the AFK watcher returns windows to their own desktop, not the project's.
            returning = returning_position(str(entry.get("tmux_name") or ""))
            if returning:
                desktop = returning.get("workspace")
                workspace = None if desktop is None else int(desktop) + 1
            else:
                if project_path:
                    workspace = resolve_project_placement(project_path, launch_env=launch_env).workspace
                if workspace is None:
                    workspace = _transfer_source_workspace(launch_env)
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("settling workspace unavailable feature_key=%s error=%s", feature_key, exc)
    print(workspace, file=sys.stderr)
    return workspace


# Terminals whose process remains the OS window. GNOME Terminal's client
# exits after handing the command to its server, so an early exit there is
# not proof that the window failed to map.
_FOREGROUND_TERMINAL_NAMES = frozenset({"kitty", "konsole", "xterm"})
_TERMINAL_STARTUP_GRACE_SECONDS = 1.0


def _foreground_terminal_exited(process: object, grace_seconds: float) -> bool:
    """Return whether a foreground terminal quit during startup.

    Parameters: process - spawned terminal process; grace_seconds - how long a
        still-running process is watched before it counts as staying up.

    Returns: True when the process reports an exit code within the grace period.
    """
    print(f"process={process} grace_seconds={grace_seconds}")
    poll = getattr(process, "poll", None)
    if not callable(poll):
        print(False)
        return False
    if poll() is not None:
        print(True)
        return True
    if grace_seconds <= 0:
        print(False)
        return False
    time.sleep(grace_seconds)
    exited = poll() is not None
    print(exited)
    return exited


def _terminal_stderr_text(process: object) -> str:
    """Read stderr from a terminal process that has already exited.

    Parameters: process - spawned terminal process.

    Returns: decoded stderr text, or an empty string when none is available.
    """
    print(f"process={process}")
    pipe = getattr(process, "stderr", None)
    read = getattr(pipe, "read", None)
    if not callable(read):
        print("")
        return ""
    try:
        payload = read()
    except OSError:
        print("")
        return ""
    if isinstance(payload, bytes):
        text = payload.decode("utf-8", "replace").strip()
    else:
        text = str(payload or "").strip()
    print(text)
    return text


def _notes_startup_restore_requested() -> bool:
    """Identify a background session attach requested by Notes at login.

    Parameters: none.
    Returns: whether the current attach is part of Notes login recovery.
    """
    print("parameters=none", file=sys.stderr)
    requested = os.environ.get("KBW_STARTUP_RESTORE") == "1"
    print(requested, file=sys.stderr)
    return requested


def _startup_session_is_hidden(session_id: str, root: Path | None) -> bool:
    """Check whether the taskbar saved this exact ACC session as hidden.

    Parameters: session_id - stable ACC registry identity; root - optional state directory.
    Returns: whether the persisted taskbar visibility list contains this session.
    """
    print(f"session_id={session_id} root={root}", file=sys.stderr)
    ledger = (root if root is not None else state_dir()) / "model-status-hidden-instances.json"
    try:
        keys = json.loads(ledger.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        keys = []
    result = isinstance(keys, list) and session_id in keys
    print(result, file=sys.stderr)
    return result


def startup_restore_monitor(monitor: int | None) -> int | None:
    """Select a startup display other than monitor one for a session without a saved display.

    Parameters: monitor - preferred workspace or default display.
    Returns: a connected non-first monitor, or None if none can be verified.
    """
    print(f"monitor={monitor}")
    available = {row['monitor'] for row in read_monitor_layout() if row['monitor'] != 1}
    primary = default_placement_monitor(None)
    result = monitor if monitor in available else primary if primary in available else min(available, default=None)
    print(result)
    return result
