"""scripts/acc_workspace_placement.py — schedule slice.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path




def _placement_runner_argv(
    pid: int,
    workspace: int | None,
    monitor: int | None,
    tile: str | None,
    *,
    window_id: str = "",
) -> list[str]:
    """Build the argv that runs this module as a standalone placement runner.

    Args:
        pid: Spawned terminal process id; ignored when ``window_id`` is given.
        workspace: 1-based target workspace, or ``None``.
        monitor: 1-based target monitor, or ``None``.
        tile: Half-screen tile mode, or ``None``.
        window_id: X11 window id for an in-place launch, or ``""`` to use
            ``pid``.

    Returns:
        A full interpreter argv; only the resolved fields are passed on.
    """
    argv = [
        sys.executable or "python3",
        str(Path(__file__).resolve()),
    ]
    argv.extend(["--window", window_id] if window_id else ["--pid", str(pid)])
    if workspace is not None:
        argv.extend(["--workspace", str(workspace)])
    if monitor is not None:
        argv.extend(["--monitor", str(monitor)])
    if tile is not None:
        argv.extend(["--tile", tile])
    return argv


def schedule_terminal_placement(
    pid: int,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
) -> None:
    """Place a newly spawned terminal once its X11 window maps.

    The work runs in a **detached child process**, not a thread. Agent launchers
    spawn the terminal and then immediately exec the agent or exit, so a
    background thread is torn down at interpreter shutdown long before the
    Kitty window is mapped and findable by pid — placement would be scheduled
    and silently never applied. The detached runner survives that exit.

    Args:
        pid: Spawned terminal process id.
        workspace: 1-based target workspace, or ``None``.
        monitor: 1-based target monitor, or ``None``.
        tile: Half-screen tile mode, or ``None``.
    """
    try:
        subprocess.Popen(
            _placement_runner_argv(pid, workspace, monitor, tile),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning(
            "terminal placement runner spawn failed pid=%s: %s; placing inline",
            pid,
            exc,
        )
        place_terminal_process(
            pid, workspace=workspace, monitor=monitor, tile=tile
        )
        return
    logger.info(
        "terminal placement scheduled pid=%s workspace=%s monitor=%s tile=%s",
        pid,
        workspace,
        monitor,
        tile,
    )


def schedule_window_placement(
    window_id: str,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
) -> None:
    """Place the terminal window an in-place launch is about to exec inside.

    An in-place attach replaces this process with ``tmux attach``, so the move
    must run in a **detached child process** scheduled before the exec — the
    same reason :func:`schedule_terminal_placement` detaches. There is no
    inline fallback: placing inline here would block the agent launch behind
    the workspace settle loop.

    Args:
        window_id: X11 window id of the terminal running the launch.
        workspace: 1-based target workspace, or ``None``.
        monitor: 1-based target monitor, or ``None``.
        tile: Half-screen tile mode, or ``None``.
    """
    window_id = (window_id or "").strip()
    if not window_id:
        logger.debug("window placement skipped: no window id for in-place launch")
        return
    if workspace is None and monitor is None and tile is None:
        logger.debug(
            "window placement skipped window=%s: nothing to place", window_id
        )
        return
    try:
        subprocess.Popen(
            _placement_runner_argv(0, workspace, monitor, tile, window_id=window_id),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.warning(
            "window placement runner spawn failed window=%s: %s", window_id, exc
        )
        return
    logger.info(
        "window placement scheduled window=%s workspace=%s monitor=%s tile=%s",
        window_id,
        workspace,
        monitor,
        tile,
    )


def schedule_terminal_monitor_placement(pid: int, monitor: int) -> None:
    """Schedule a monitor-only placement (compatibility surface).

    Args:
        pid: Spawned terminal process id.
        monitor: 1-based target monitor.
    """
    schedule_terminal_placement(pid, monitor=monitor)
