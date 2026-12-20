"""scripts/acc_workspace_placement.py — current slice.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Any, Callable




def current_window_id(
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Return the X11 window id of the terminal this process is running in.

    ``WINDOWID`` is exported by Kitty and most X11 emulators and is the exact,
    race-free answer. Emulators that do not export it fall back to the focused
    window, which is the launching terminal at the moment a command-line agent
    launch runs.

    Args:
        which: Injectable executable lookup.
        run: Injectable subprocess runner.

    Returns:
        The window id, or ``""`` when no window could be identified.
    """
    window_id = (os.environ.get("WINDOWID") or "").strip()
    if window_id:
        return window_id
    executable_lookup = which or shutil.which
    xdotool = executable_lookup("xdotool")
    if not xdotool:
        logger.debug("current window lookup skipped: xdotool unavailable")
        return ""
    try:
        active = run(
            [xdotool, "getactivewindow"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("current window lookup failed: %s", exc)
        return ""
    if active.returncode != 0:
        logger.warning("current window lookup rejected status=%s", active.returncode)
        return ""
    return (active.stdout or "").strip()


def read_window_wm_class(
    window_id: str,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Return the X11 ``WM_CLASS`` class string for ``window_id``.

    GNOME matches desktop icons against the class (second) field. Failures
    return empty so callers treat the window as unbranded rather than
    guessing a provider.
    """
    wid = str(window_id or "").strip()
    if not wid:
        return ""
    try:
        result = run(
            ["xprop", "-id", wid, "WM_CLASS"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("WM_CLASS lookup failed window=%s: %s", wid, exc)
        return ""
    if result.returncode != 0:
        logger.debug(
            "WM_CLASS lookup rejected window=%s status=%s",
            wid,
            result.returncode,
        )
        return ""
    quoted = re.findall(r'"([^"]*)"', result.stdout or "")
    if not quoted:
        return ""
    return quoted[-1]


def current_window_wm_class(
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Return ``WM_CLASS`` for the terminal this process is running in."""
    return read_window_wm_class(current_window_id(which=which, run=run), run=run)
