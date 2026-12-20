"""scripts/acc_rate_limit_windows.py — process slice.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from tracker_sessions import list_sessions, state_dir




def process_table(proc_root: Path | None = None) -> dict[int, tuple[int, str]]:
    """Return ``pid -> (ppid, command line)`` for every readable process.

    Read once per invocation so mapping many windows to their tmux sessions
    costs one ``/proc`` sweep instead of a subprocess per window.

    Args:
        proc_root: Optional ``/proc`` override (tests).

    Returns:
        Mapping of process id to its parent id and space-joined command line.
        Processes that exited mid-sweep are simply absent.
    """
    root = proc_root or Path("/proc")
    table: dict[int, tuple[int, str]] = {}
    try:
        entries = list(root.iterdir())
    except OSError as exc:
        logger.warning("process table unreadable root=%s: %s", root, exc)
        return table
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            status = (entry / "status").read_text(encoding="utf-8", errors="replace")
            cmdline = (entry / "cmdline").read_bytes()
        except (OSError, ValueError):
            continue
        ppid = 0
        for line in status.splitlines():
            if line.startswith("PPid:"):
                try:
                    ppid = int(line.split(":", 1)[1].strip())
                except ValueError:
                    ppid = 0
                break
        command = cmdline.replace(b"\0", b" ").decode("utf-8", "replace").strip()
        table[int(entry.name)] = (ppid, command)
    return table


def _children_by_parent(table: Mapping[int, tuple[int, str]]) -> dict[int, list[int]]:
    """Return ``ppid -> child pids`` for one process table snapshot."""
    children: dict[int, list[int]] = {}
    for pid, (ppid, _command) in table.items():
        children.setdefault(ppid, []).append(pid)
    return children


def tmux_session_for_pid(
    pid: int,
    *,
    table: Mapping[int, tuple[int, str]],
    children: Mapping[int, list[int]] | None = None,
) -> str:
    """Return the ACC tmux session a window's process tree is attached to.

    Args:
        pid: Process id owning the X11 window.
        table: Process table from :func:`process_table`.
        children: Optional precomputed parent → children index.

    Returns:
        The ``acc-<kind>-<id>`` session name, or "" when this tree runs no ACC
        agent (an ordinary terminal window).
    """
    index = children if children is not None else _children_by_parent(table)
    seen: set[int] = set()
    pending = [pid]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        entry = table.get(current)
        if entry is not None:
            command = entry[1]
            # Require a real tmux client: prompt text quoted into a launcher
            # command line must never be mistaken for a session attachment.
            if "tmux" in command:
                match = TMUX_SESSION_RE.search(command)
                if match is not None:
                    return match.group(0)
        pending.extend(index.get(current, ()))
    return ""


def _codex_instances_by_session(rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Return ``tmux session -> ACC_CODEX_INSTANCE`` for registry rows."""
    pins: dict[str, str] = {}
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        tmux_name = str(row.get("tmux_name") or "").strip()
        if not tmux_name or tmux_name in pins:
            continue
        launch_env = row.get("launch_env")
        if not isinstance(launch_env, Mapping):
            continue
        pin = str(launch_env.get(CODEX_INSTANCE_ENV) or "").strip()
        if pin:
            pins[tmux_name] = pin
    return pins


def _window_ids(
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> list[str]:
    """Return every agent-class X11 window id, minimized ones included.

    ``--onlyvisible`` is deliberately omitted: the restore side must find the
    windows this tool minimized, and they are no longer visible.
    """
    try:
        result = run(
            [xdotool, "search", "--class", AGENT_WINDOW_CLASS],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("agent window search failed: %s", exc)
        return []
    if result.returncode != 0:
        # xdotool exits non-zero when nothing matched, which is not an error.
        return []
    return [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]


def _window_pid(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> int:
    """Return the process id owning one X11 window, or ``0`` when unknown."""
    try:
        result = run(
            [xdotool, "getwindowpid", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("window pid lookup failed window=%s: %s", window_id, exc)
        return 0
    if result.returncode != 0:
        return 0
    try:
        return int((result.stdout or "").strip())
    except ValueError:
        return 0


@log_call(logger)
def discover_agent_windows(
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    table: Mapping[int, tuple[int, str]] | None = None,
    registry_rows: Iterable[Mapping[str, Any]] | None = None,
) -> list[AgentWindow]:
    """Return the ACC agent terminals currently on this X11 display.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        table: Optional process table override (tests).
        registry_rows: Optional session registry rows override (tests).

    Returns:
        One :class:`AgentWindow` per window that owns an ACC tmux session,
        ordered as ``xdotool`` reported them. Empty when ``xdotool`` is
        unavailable, which is logged rather than raised: the hotkey must not
        crash on a machine without it.
    """
    xdotool = which("xdotool")
    if not xdotool:
        logger.warning("xdotool unavailable; cannot enumerate agent windows")
        return []
    snapshot = table if table is not None else process_table()
    children = _children_by_parent(snapshot)
    rows = registry_rows if registry_rows is not None else list_sessions()
    pins = _codex_instances_by_session(rows)
    windows: list[AgentWindow] = []
    seen_sessions: set[str] = set()
    for window_id in _window_ids(xdotool=xdotool, run=run):
        pid = _window_pid(window_id, xdotool=xdotool, run=run)
        if not pid:
            continue
        tmux_name = tmux_session_for_pid(pid, table=snapshot, children=children)
        if not tmux_name or tmux_name in seen_sessions:
            # One tmux session is attached from exactly one terminal window;
            # a duplicate means xdotool reported a child frame of the same
            # window, which must not be hidden twice.
            continue
        match = TMUX_SESSION_RE.fullmatch(tmux_name)
        kind = match.group(1) if match else ""
        seen_sessions.add(tmux_name)
        windows.append(
            AgentWindow(
                window_id=window_id,
                pid=pid,
                tmux_name=tmux_name,
                kind=kind,
                codex_instance=pins.get(tmux_name, ""),
            )
        )
    logger.info("discovered agent windows count=%d", len(windows))
    return windows
