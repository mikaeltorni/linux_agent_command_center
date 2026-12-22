"""scripts/acc_workspace_placement.py — settle slice.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any, Callable




def _settle_windows_on_workspace(
    lookup: Callable[[], list[str]],
    workspace: int,
    *,
    target: str,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = 10,
    delay: float = 0.5,
) -> tuple[list[str], bool]:
    """Move every window ``lookup`` reports to ``workspace`` until it is stable.

    Kitty can expose a short-lived transient window before its real window
    maps, so a single search-and-move races the window manager and may relocate
    only the transient. This mirrors Phrase Automation's ``place_window_in_
    workspace``: re-run the lookup, move and verify every window found, and
    succeed only once two consecutive rounds return the same verified set. An
    in-place launch passes a lookup returning its own already-mapped window, so
    the same verify-and-retry loop covers a move the window manager rejects
    while the desktop is busy.

    Args:
        lookup: Callable returning the current target window ids.
        workspace: 1-based target workspace.
        target: Human-readable target description used in logs.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.
        sleep: Injectable sleep used between rescans.
        attempts: Maximum rescan rounds before giving up.
        delay: Seconds waited between rescan rounds.

    Returns:
        A ``(window_ids, verified)`` pair. ``verified`` is ``False`` when the
        loop exhausted ``attempts`` without a stable, confirmed window set.
    """
    previous_verified: list[str] | None = None
    window_ids: list[str] = []
    for attempt in range(attempts):
        if attempt:
            sleep(delay)
        window_ids = lookup()
        verified = bool(window_ids) and all(
            _move_window_to_workspace(
                window_id, workspace, xdotool=xdotool, run=run
            )
            for window_id in window_ids
        )
        if verified and window_ids == previous_verified:
            return window_ids, True
        previous_verified = window_ids if verified else None
    if window_ids:
        logger.warning(
            "terminal workspace placement unverified %s workspace=%s windows=%s",
            target,
            workspace,
            window_ids,
        )
    return window_ids, False


def call_window_hotkey_method(
    window_id: str,
    method_name: str,
    *,
    xdotool: str,
    gdbus: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
    background: bool = False,
) -> bool:
    """Invoke a MonitorWindowHotkeys action on one explicit window.

    Background placement targets the XID directly and never activates a window.
    Interactive consumers retain the focused-window action by default. Method
    names are the same ones the Ctrl+Back tiler and Phrase Automation use (``MoveToMonitor1``-``6``,
    ``TileLeftHalf`` and friends).

    Args:
        window_id: X11 window id reported by ``xdotool search``.
        method_name: Bare extension method name, without its interface prefix.
        xdotool: Resolved ``xdotool`` executable path.
        gdbus: Resolved ``gdbus`` executable path.
        run: Injectable subprocess runner.
        background: Preserve focus and the active workspace when true.

    Returns:
        ``True`` when the extension reported a successful call.
    """
    action = "PerformWindowAction" if background else method_name
    method = f"{MONITOR_WINDOW_HOTKEYS_INTERFACE}.{action}"
    try:
        if not background:
            activated = run(
                [xdotool, "windowactivate", "--sync", window_id],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            if activated.returncode != 0:
                return False
        placed = run(
            [
                gdbus,
                "call",
                "--session",
                "--dest",
                MONITOR_WINDOW_HOTKEYS_BUS,
                "--object-path",
                MONITOR_WINDOW_HOTKEYS_PATH,
                "--method",
                method,
                *([window_id, method_name] if background else []),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "terminal window hotkey call failed window=%s method=%s: %s",
            window_id,
            method_name,
            exc,
        )
        return False
    if placed.returncode != 0:
        logger.warning(
            "terminal window hotkey call rejected window=%s method=%s status=%s",
            window_id,
            method_name,
            placed.returncode,
        )
        return False
    return True
