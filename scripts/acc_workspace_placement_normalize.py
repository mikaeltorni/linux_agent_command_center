"""scripts/acc_workspace_placement.py — normalize slice.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from typing import Any, Callable




def _normalized_workspace(value: object) -> int | None:
    """Return a valid 1-based workspace number, or ``None`` when unusable."""
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if not WORKSPACE_MIN <= value <= WORKSPACE_MAX:
        return None
    return value


def _normalized_monitor(value: object) -> int | None:
    """Return a valid 1-based monitor number, or ``None`` when unusable."""
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if not MONITOR_MIN <= value <= MONITOR_MAX:
        return None
    return value


def _primary_monitor_from_display_config(payload: str) -> int | None:
    """Parse GNOME's logical monitor order and find its primary display.

    Parameters: payload - Mutter GetCurrentState output in GVariant text format.
    Returns: the 1-based primary monitor number, or None when unresolvable.
    """
    print(f"payload={payload}")
    # Mode tuples start with a quoted mode id; only logical monitor tuples
    # have x, y, scale, transform and a primary flag before connector specs.
    flags = re.findall(
        r"\(-?\d+,\s*-?\d+,\s*[\d.]+,\s*(?:uint32\s+)?\d+,\s*(true|false),\s*\[\('",
        payload,
    )
    result = next((index + 1 for index, flag in enumerate(flags) if flag == "true"), None)
    result = _normalized_monitor(result)
    print(result)
    return result


def default_placement_monitor(
    configured: int | None,
    *,
    which: Callable[[str], str | None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] | None = None,
) -> int | None:
    """Use a configured launch monitor or GNOME's primary display.

    Parameters: configured - validated optional workspace monitor; which - injectable
        executable lookup; run - injectable subprocess runner.
    Returns: the configured or primary 1-based monitor, or None when unknown.
    """
    print(f"configured={configured} which={which} run={run}")
    if configured is not None:
        print(configured)
        return configured
    gdbus = (which or shutil.which)("gdbus")
    if not gdbus:
        print(None)
        return None
    try:
        state = (run or subprocess.run)(
            [gdbus, "call", "--session", "--dest", "org.gnome.Mutter.DisplayConfig",
             "--object-path", "/org/gnome/Mutter/DisplayConfig", "--method",
             "org.gnome.Mutter.DisplayConfig.GetCurrentState"],
            check=False, capture_output=True, text=True, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        print(None)
        return None
    result = _primary_monitor_from_display_config(state.stdout or "") if state.returncode == 0 else None
    print(result)
    return result
