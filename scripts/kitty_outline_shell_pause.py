"""kitty_outline_shell_pause.py — idle the outline helper while GNOME Shell restarts.

An in-place Shell restart leaves X11 without a window manager while every window
is re-adopted. Outline polling and reparenting in that phase slow the Shell's own
startup requests, so the helper stops its X11 work until the Shell has settled.
"""
from __future__ import annotations

import ctypes
import sys
from typing import Any

# The client list came back about 3.2 s before the Shell was ready when measured.
SETTLE_SECONDS = 5.0
PAUSED_POLL_SECONDS = 0.1


class ShellRestartPause:
    """Track whether outline work must wait for the window manager."""

    def __init__(self) -> None:
        """Start unpaused, with no window manager seen yet.

        Parameters: self - pause state.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        self._seen = False
        self._paused = False
        self._ready_since: float | None = None
        print(None, file=sys.stderr)

    def update(self, ready: bool, now: float) -> bool:
        """Advance the pause with one window-manager sample.

        A display that never had a window manager does not pause.
        Parameters: self - pause state; ready - manager and its client list exist;
            now - monotonic seconds.
        Returns: True while outline work must wait.
        """
        print(f"self={object.__repr__(self)} ready={ready} now={now}", file=sys.stderr)
        if not ready:
            self._paused = self._seen
            self._ready_since = None
        else:
            self._seen = True
            if self._ready_since is None:
                self._ready_since = now
            if self._paused and now - self._ready_since >= SETTLE_SECONDS:
                self._paused = False
        print(self._paused, file=sys.stderr)
        return self._paused


def window_manager_ready(x11: Any, dpy: Any, screen: int, root: int) -> bool:
    """Check for a window manager that has published its client windows.

    Parameters: x11 - configured libX11; dpy - open display; screen - screen number;
        root - root window ID.
    Returns: True when WM_Sn is owned and _NET_CLIENT_LIST is not empty.
    """
    print(f"x11={x11} dpy={dpy} screen={screen} root={root}", file=sys.stderr)
    owner = x11.XGetSelectionOwner(dpy, x11.XInternAtom(dpy, f"WM_S{screen}".encode(), False))
    if not owner:
        print(False, file=sys.stderr)
        return False
    kind, count, remaining = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
    width, value = ctypes.c_int(), ctypes.c_void_p()
    status = x11.XGetWindowProperty(
        dpy, root, x11.XInternAtom(dpy, b"_NET_CLIENT_LIST", False), 0, 1, False, 0,
        ctypes.byref(kind), ctypes.byref(width), ctypes.byref(count),
        ctypes.byref(remaining), ctypes.byref(value),
    )
    if value:
        x11.XFree(value)
    result = status == 0 and count.value > 0
    print(result, file=sys.stderr)
    return result
