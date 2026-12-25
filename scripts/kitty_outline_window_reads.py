"""kitty_outline_window_reads.py — read window boxes and properties over an open X11 connection.

The outline helper samples every terminal at the display refresh rate, so these
reads must cost one round trip each and never start a command.
"""
from __future__ import annotations

import ctypes
import sys
from typing import Any, Mapping, NamedTuple, Sequence

import acc_native
from acc_logging_utils import get_logger

LOGGER = get_logger(__name__)

MAX_PROPERTY_ITEMS = 64
CARD32_MASK = 0xFFFFFFFF


def read_cardinals(x11: Any, dpy: Any, win: int, atom: int, cardinal: int) -> tuple[int, ...]:
    """Read a CARDINAL list property of one window.

    Parameters: x11 - configured libX11; dpy - open display; win - window ID;
        atom - property atom; cardinal - CARDINAL type atom.
    Returns: property values, or an empty tuple when missing or unreadable.
    """
    print(f"x11={x11} dpy={dpy} win={win} atom={atom} cardinal={cardinal}", file=sys.stderr)
    kind, count, remaining = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
    width, value = ctypes.c_int(), ctypes.c_void_p()
    status = x11.XGetWindowProperty(
        dpy, win, atom, 0, MAX_PROPERTY_ITEMS, False, cardinal,
        ctypes.byref(kind), ctypes.byref(width), ctypes.byref(count),
        ctypes.byref(remaining), ctypes.byref(value),
    )
    result: tuple[int, ...] = ()
    try:
        if status == 0 and value and kind.value == cardinal and width.value == 32:
            items = ctypes.cast(value, ctypes.POINTER(ctypes.c_ulong))
            # Xlib widens each 32-bit item to a signed long.
            result = tuple(int(item) & CARD32_MASK for item in items[: count.value])
    finally:
        if value:
            x11.XFree(value)
    print(result, file=sys.stderr)
    return result


def read_client_box(x11: Any, dpy: Any, win: int, root: int) -> tuple[int, int, int, int] | None:
    """Read one window's box relative to the root window.

    Parameters: x11 - configured libX11; dpy - open display; win - window ID;
        root - root window ID.
    Returns: (x, y, width, height), or None when the window is gone.
    """
    print(f"x11={x11} dpy={dpy} win={win} root={root}", file=sys.stderr)
    parent, child = ctypes.c_ulong(), ctypes.c_ulong()
    x, y = ctypes.c_int(), ctypes.c_int()
    w, h, border, depth = (ctypes.c_uint() for _ in range(4))
    result = None
    if x11.XGetGeometry(
        dpy, win, ctypes.byref(parent), ctypes.byref(x), ctypes.byref(y),
        ctypes.byref(w), ctypes.byref(h), ctypes.byref(border), ctypes.byref(depth),
    ) and x11.XTranslateCoordinates(
        dpy, win, root, -int(border.value), -int(border.value),
        ctypes.byref(x), ctypes.byref(y), ctypes.byref(child),
    ):
        result = (int(x.value), int(y.value), int(w.value), int(h.value))
    print(result, file=sys.stderr)
    return result


class MonitorRect(NamedTuple):
    """One monitor of the desktop, in root coordinates."""

    x: int
    y: int
    width: int
    height: int


def number_windows(
    samples: Mapping[str, tuple[int | None, tuple[int, int, int, int] | None]], monitors: Sequence[MonitorRect]
) -> dict[str, tuple[int, int | None]]:
    """Number the terminals of every workspace the way they look on screen.

    Parameters: samples - workspace and box per note, the box None for a missing window; monitors - layout.
    Returns: number from 1 and monitor rank per placed note.
    """
    print(f"samples={len(samples)} monitors={len(monitors)}", file=sys.stderr)
    windows = [(key, desktop, box) for key, (desktop, box) in samples.items() if box is not None]
    result = acc_native.call(LOGGER, "number_windows", windows=windows, monitors=list(monitors))
    print(f"result={len(result)}", file=sys.stderr)
    return result
