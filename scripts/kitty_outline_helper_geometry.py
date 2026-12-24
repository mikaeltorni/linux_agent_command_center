"""kitty_outline_helper.py — window geometry, frame extents and desktop readers over the open X11 connection.
"""
from __future__ import annotations

from typing import Any

from kitty_outline import frame_geometry_from_client_and_extents  # type: ignore


def read_window_geometry(display: Any, x11_id: int) -> tuple[int, int, int, int] | None:
    """Return the visible window box ``(x, y, w, h)`` for outlining.

    Uses the client box expanded only by ``_NET_FRAME_EXTENTS`` (titlebar). Does
    not use the WM reparent parent box: it includes CSD drop shadows and makes
    Super+T outlines look loose or spilled into neighboring tiles.
    Parameters: display - open X11 display; x11_id - terminal window ID.
    Returns: visible box, or None when the window is gone.
    """
    print(f"display={object.__repr__(display)} x11_id={x11_id}")
    client = display.client_box(x11_id) if x11_id else None
    if client is None:
        print(None)
        return None
    extents = display.cardinals(x11_id, "_NET_FRAME_EXTENTS")
    left, right, top, bottom = extents[:4] if len(extents) >= 4 else (0, 0, 0, 0)
    result = frame_geometry_from_client_and_extents(
        *client, left=left, right=right, top=top, bottom=bottom
    )
    print(result)
    return result


def read_window_desktop(display: Any, x11_id: int) -> int | None:
    """Return the 0-based workspace of a window.

    Parameters: display - open X11 display; x11_id - terminal window ID.
    Returns: workspace, 0xFFFFFFFF for a sticky window, or None when unset.
    """
    print(f"display={object.__repr__(display)} x11_id={x11_id}")
    values = display.cardinals(x11_id, "_NET_WM_DESKTOP") if x11_id else ()
    result = values[0] if values else None
    print(result)
    return result


def read_current_desktop(display: Any) -> int | None:
    """Return the 0-based workspace currently on screen.

    Parameters: display - open X11 display.
    Returns: workspace, or None when the window manager has not set it.
    """
    print(f"display={object.__repr__(display)}")
    values = display.cardinals(display.root, "_NET_CURRENT_DESKTOP")
    result = values[0] if values else None
    print(result)
    return result
