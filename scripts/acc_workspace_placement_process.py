"""scripts/acc_workspace_placement.py — process slice.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any, Callable




def place_terminal_process(
    pid: int,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    ready_windows: list[str] | None = None,
    include_minimized: bool = False,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place the X11 windows owned by ``pid`` on its project desktop.

    The workspace move runs first and the monitor move second, matching Phrase
    Automation's ``run_terminal_placement`` so a raw command-line launch lands
    exactly where a Notes-originated launch would. Missing tools or a failed
    lookup soft-fail without disturbing any other window.

    Parameters: pid: Spawned terminal process id.
        workspace: 1-based target workspace, or ``None`` to leave the desktop.
        monitor: 1-based target monitor, or ``None`` to leave the monitor.
        tile: Half-screen tile mode, or ``None`` to leave the window untiled.
        ready_windows: Optional collector for mapped and placed XIDs. Suppresses individual tiling.
        include_minimized: Match iconified windows for background placement.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between workspace rescans.
        attempts: Maximum workspace rescan rounds before giving up.
        delay: Seconds waited between workspace rescan rounds.

    Returns: True when at least one window was placed successfully.
    """
    print(f"pid={pid} workspace={workspace} monitor={monitor} tile={tile} ready_windows={ready_windows} "
          f"include_minimized={include_minimized} which={which} run={run} sleep={sleep} attempts={attempts} delay={delay}")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        print(False)
        return False
    result = _place_windows(
        lambda xdotool, runner: _window_ids_for_pid(
            pid, xdotool=xdotool, run=runner, wait=ready_windows is None,
            include_minimized=include_minimized,
        ),
        target=f"pid={pid}",
        workspace=workspace,
        monitor=monitor,
        tile=tile,
        auto_grid=ready_windows is None,
        ready_windows=ready_windows,
        which=which,
        run=run,
        sleep=sleep,
        attempts=attempts,
        delay=delay,
    )
    print(result)
    return result


def place_terminal_process_on_monitor(
    pid: int,
    monitor: int,
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Move every visible X11 window owned by ``pid`` to ``monitor``.

    Compatibility surface over :func:`place_terminal_process` for callers that
    only route the monitor.

    Args:
        pid: Spawned terminal process id.
        monitor: 1-based target monitor from Phrase Automation (1 through 6).
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when at least one terminal window was moved successfully.
    """
    return place_terminal_process(pid, monitor=monitor, which=which, run=run)
