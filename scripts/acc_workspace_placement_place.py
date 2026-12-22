"""scripts/acc_workspace_placement.py — place slice.
"""
from __future__ import annotations
import sys

import shutil
import subprocess
import time
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call




@log_call(logger)
def _place_windows(
    lookup: Callable[[str, Callable[..., subprocess.CompletedProcess[str]]], list[str]],
    *,
    target: str,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    auto_grid: bool = False,
    ready_windows: list[str] | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place the windows ``lookup`` reports on their project desktop.

    Thin wrapper delegating to __place_windows_impl.
    Parameters: lookup, target, workspace, monitor, tile, auto_grid, ready_windows, which, run, sleep, attempts, delay.
    Returns: the __place_windows_impl result.
    """
    print(f"lookup={lookup}, target={target}, workspace={workspace}, monitor={monitor}, tile={tile}, auto_grid={auto_grid}, ready_windows={ready_windows}, which={which}, run={run}, sleep={sleep}, attempts={attempts}, delay={delay}", file=sys.stderr)
    _result = __place_windows_impl(lookup, target=target, workspace=workspace, monitor=monitor, tile=tile, auto_grid=auto_grid, ready_windows=ready_windows, which=which, run=run, sleep=sleep, attempts=attempts, delay=delay)
    print(_result, file=sys.stderr)
    return _result

def __place_windows_impl(
    lookup: Callable[[str, Callable[..., subprocess.CompletedProcess[str]]], list[str]],
    *,
    target: str,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    auto_grid: bool = False,
    ready_windows: list[str] | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place the windows ``lookup`` reports on their project desktop.

    Shared core behind :func:`place_terminal_process` (spawned launches, found
    by pid) and :func:`place_terminal_window` (in-place launches, which already
    know their own window). The workspace move runs first and the monitor move
    second, matching Phrase Automation's ``run_terminal_placement`` so a raw
    command-line launch lands exactly where a Notes-originated launch would.
    Missing tools or a failed lookup soft-fail without disturbing any other
    window.

    Parameters: lookup: Callable receiving ``(xdotool, run)`` and returning window ids.
        target: Human-readable target description used in logs.
        workspace: 1-based target workspace, or ``None`` to leave the desktop.
        monitor: 1-based target monitor, or ``None`` to leave the monitor.
        tile: Half-screen tile mode, or ``None`` to leave the window untiled.
        auto_grid: Retile the new window's application group after placement.
        ready_windows: Optional collector for windows that completed placement.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between workspace rescans.
        attempts: Maximum workspace rescan rounds before giving up.
        delay: Seconds waited between workspace rescan rounds.

    Returns: True when at least one window was placed successfully.
    """
    print(f"lookup={lookup} target={target} workspace={workspace} monitor={monitor} tile={tile} "
          f"auto_grid={auto_grid} ready_windows={ready_windows} which={which} run={run} "
          f"sleep={sleep} attempts={attempts} delay={delay}")
    workspace = _normalized_workspace(workspace)
    monitor = _normalized_monitor(monitor)
    tile = _normalized_tile(tile)
    hotkey_methods: list[str] = []
    if monitor is not None:
        hotkey_methods.append(f"MoveToMonitor{monitor}")
    if tile is not None:
        hotkey_methods.append(_TILE_HALF_METHODS[tile])
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    gdbus = executable_lookup("gdbus")
    if not xdotool or (hotkey_methods and not gdbus):
        logger.warning(
            "terminal placement unavailable %s workspace=%s monitor=%s "
            "tile=%s xdotool=%s gdbus=%s",
            target,
            workspace,
            monitor,
            tile,
            bool(xdotool),
            bool(gdbus),
        )
        print(False)
        return False
    if workspace is not None:
        # Settling the workspace first also gives the real Kitty window time to
        # map, so the monitor and tile hotkeys act on it rather than on a
        # transient placeholder.
        window_ids, workspace_verified = _settle_windows_on_workspace(
            lambda: lookup(xdotool, run),
            workspace,
            target=target,
            xdotool=xdotool,
            run=run,
            sleep=sleep,
            attempts=attempts,
            delay=delay,
        )
    else:
        window_ids = []
        for attempt in range(attempts):
            window_ids = lookup(xdotool, run)
            if window_ids:
                break
            if attempt + 1 < attempts:
                sleep(delay)
        workspace_verified = False
    placed = 0
    for window_id in window_ids:
        moved = workspace_verified
        actions_succeeded = True
        for method_name in hotkey_methods:
            succeeded = _call_window_hotkey_method(
                window_id,
                method_name,
                xdotool=xdotool,
                gdbus=gdbus,
                run=run,
                background=True,
            )
            actions_succeeded = actions_succeeded and succeeded
            moved = moved or succeeded
        if ready_windows is not None and (workspace is None or workspace_verified) and actions_succeeded:
            ready_windows.append(window_id)
        if auto_grid and (workspace is None or workspace_verified):
            moved = tile_window_group(window_id, gdbus=gdbus, run=run) or moved
        if moved:
            placed += 1
    if placed:
        logger.info(
            "terminal placement complete %s workspace=%s monitor=%s tile=%s "
            "windows=%s",
            target,
            workspace,
            monitor,
            tile,
            placed,
        )
    result = placed > 0
    print(result)
    return result


def place_terminal_window(
    window_id: str,
    *,
    workspace: int | None = None,
    monitor: int | None = None,
    tile: str | None = None,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> bool:
    """Place one already-mapped X11 window on its project desktop.

    Used by in-place command-line launches, which attach the agent inside the
    terminal the user typed in: there is no spawned pid to search for, and the
    launching window is known exactly from ``WINDOWID``. Targeting the window
    id rather than the emulator pid also protects desktops where one terminal
    process owns several OS windows — only the launching window is moved.

    Args:
        window_id: X11 window id of the terminal running the launch.
        workspace: 1-based target workspace, or ``None`` to leave the desktop.
        monitor: 1-based target monitor, or ``None`` to leave the monitor.
        tile: Half-screen tile mode, or ``None`` to leave the window untiled.
        which: Injectable executable lookup.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between workspace retries.
        attempts: Maximum workspace retry rounds before giving up.
        delay: Seconds waited between workspace retry rounds.

    Returns:
        ``True`` when the window was placed successfully.
    """
    window_id = (window_id or "").strip()
    if not window_id:
        logger.debug("terminal placement skipped: no window id for in-place launch")
        return False
    return _place_windows(
        lambda _xdotool, _run: [window_id],
        target=f"window={window_id}",
        workspace=workspace,
        monitor=monitor,
        tile=tile,
        which=which,
        run=run,
        sleep=sleep,
        attempts=attempts,
        delay=delay,
    )
