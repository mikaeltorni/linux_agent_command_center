"""scripts/acc_workspace_placement.py — window_ids slice.
"""
from __future__ import annotations

import subprocess
from typing import Any, Callable




def _window_ids_for_pid(
    pid: int,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
    wait: bool = True,
    include_minimized: bool = False,
) -> list[str]:
    """Find X11 windows owned by a spawned terminal.

    Parameters: pid - terminal process id; xdotool - executable path;
        run - command runner; wait - let xdotool wait for a match;
        include_minimized - allow windows that start minimized.
    Returns: Window ids as strings, or an empty list without a match.
    """
    print(f"pid={pid} xdotool={xdotool} run={run} wait={wait} include_minimized={include_minimized}")
    flags = ["--sync"] if wait else []
    if not include_minimized:
        flags.append("--onlyvisible")
    try:
        search = run(
            [xdotool, "search", *flags, "--pid", str(pid)],
            check=False,
            capture_output=True,
            text=True,
            timeout=20 if wait else 2,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("terminal window lookup failed pid=%s: %s", pid, exc)
        print([])
        return []
    if search.returncode != 0:
        if wait:
            logger.warning(
                "terminal window lookup rejected pid=%s status=%s", pid, search.returncode
            )
        print([])
        return []
    window_ids = [line.strip() for line in (search.stdout or "").splitlines() if line.strip()]
    print(window_ids)
    return window_ids


def _window_desktop(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> int | None:
    """Return the 0-based X11 desktop currently holding one window.

    Args:
        window_id: X11 window id reported by ``xdotool search``.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.

    Returns:
        The desktop index, or ``None`` when it could not be read (an unmapped
        transient window has no ``_NET_WM_DESKTOP`` property yet).
    """
    try:
        result = run(
            [xdotool, "get_desktop_for_window", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("window desktop read failed window=%s: %s", window_id, exc)
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        return int(text)
    except ValueError:
        return None


def _move_window_to_workspace(
    window_id: str,
    workspace: int,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> bool:
    """Send one window to a 1-based workspace and confirm it landed there.

    Args:
        window_id: X11 window id reported by ``xdotool search``.
        workspace: 1-based Phrase Automation workspace number.
        xdotool: Resolved ``xdotool`` executable path.
        run: Injectable subprocess runner.

    Returns:
        ``True`` when the window reports the target 0-based desktop afterwards.
    """
    target = workspace - 1
    try:
        moved = run(
            [xdotool, "set_desktop_for_window", window_id, str(target)],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(
            "terminal workspace move failed window=%s workspace=%s: %s",
            window_id,
            workspace,
            exc,
        )
        return False
    if moved.returncode != 0:
        logger.warning(
            "terminal workspace move rejected window=%s workspace=%s status=%s",
            window_id,
            workspace,
            moved.returncode,
        )
        return False
    return _window_desktop(window_id, xdotool=xdotool, run=run) == target
