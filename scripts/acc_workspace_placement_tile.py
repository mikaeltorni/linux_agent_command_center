"""scripts/acc_workspace_placement.py — tile slice.
"""
from __future__ import annotations

import subprocess
from typing import Any, Callable

from acc_logging_utils import get_logger, log_call




# Compatibility alias: this helper was module-private until other ACC window
# tooling needed the same extension call. Kept so existing references resolve.
_call_window_hotkey_method = call_window_hotkey_method


def tile_half_method(tile: str) -> str:
    """Return the MonitorWindowHotkeys method that half-tiles a window.

    Args:
        tile: Tile mode from :data:`TILE_MODES` (``left``/``right``/``top``/
            ``bottom``).

    Returns:
        The bare extension method name, or "" when ``tile`` is unsupported.
    """
    return _TILE_HALF_METHODS.get(_normalized_tile(tile) or "", "")


@log_call(logger)
def tile_window_group(
    window_id: str,
    *,
    gdbus: str,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """Apply the Super+T grid on an X11 window's workspace without focus changes."""
    if not window_id or not gdbus:
        logger.warning("automatic tiling unavailable window=%s gdbus=%s", window_id, bool(gdbus))
        return False
    try:
        result = run(
            [gdbus, "call", "--session", "--dest", AUTOMATIC_TILING_BUS,
             "--object-path", AUTOMATIC_TILING_PATH, "--method",
             f"{AUTOMATIC_TILING_BUS}.TileWindowGroup", window_id],
            check=False, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("automatic tiling failed window=%s: %s", window_id, exc)
        return False
    if result.returncode != 0:
        logger.warning("automatic tiling rejected window=%s status=%s", window_id, result.returncode)
        return False
    logger.info("automatic tiling complete window=%s", window_id)
    return True
