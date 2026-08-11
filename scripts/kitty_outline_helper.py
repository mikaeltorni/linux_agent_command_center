"""Edge-outline helper using solid X11 windows (not GTK).

GTK RGBA/POPUP strips mapped correctly but painted pure black on this session
(xwd of the window was 100% black). A libX11 ``XCreateSimpleWindow`` with an
allocated ``background_pixel`` produces real coral pixels (verified by
screenshot + xwd).

This process is still launched with system Python (no special deps beyond
libX11). Strips are override-redirect windows stacked directly *above* the
linked Kitty frame window (sibling restack) — never raised to the global top —
so any window covering the terminal also covers its outline. Strips never
resize the Kitty OS window.

Protocol (one UTF-8 command per line on stdin)::

    UPSERT <note_id> <x11_window_id> <r> <g> <b> <opacity> <thickness>
    REMOVE <note_id>
    CLEAR
    QUIT
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import select
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any

# Flat script layout: installed next to kitty_outline.py under ACC bin_dir.
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    OutlinePlaceKey,
    edge_strip_rects,
    frame_geometry_from_client_and_extents,
    geometry_delta_large,
    outline_place_needed,
    outline_poll_seconds,
    outline_select_timeout,
    outline_visible_on_workspace,
    parse_xrandr_max_refresh_hz,
    resolve_toplevel_ancestor,
)

try:
    from acc_logging_utils import get_logger
except ImportError:  # pragma: no cover - keep helper best-effort

    def get_logger(*_args: Any, **_kwargs: Any) -> Any:
        """Return a null-handler stdlib logger when the shared logging module is absent."""
        import logging

        logger = logging.getLogger("kitty_outline_helper")
        logger.addHandler(logging.NullHandler())
        return logger


LOGGER = get_logger("kitty_outline_helper")

DEFAULT_THICKNESS = OUTLINE_THICKNESS
DEFAULT_OPACITY = OUTLINE_OPACITY


def detect_poll_seconds() -> float:
    """Poll as fast as the highest active monitor refresh (clamped)."""
    try:
        result = subprocess.run(
            ["xrandr", "--current"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        text = result.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    return outline_poll_seconds(parse_xrandr_max_refresh_hz(text))


POLL_SECONDS = detect_poll_seconds()

# --- minimal libX11 bindings -------------------------------------------------

_X11 = ctypes.CDLL(ctypes.util.find_library("X11"))
DisplayPtr = ctypes.c_void_p
Window = ctypes.c_ulong
Colormap = ctypes.c_ulong
Atom = ctypes.c_ulong

_X11.XOpenDisplay.restype = DisplayPtr
_X11.XOpenDisplay.argtypes = [ctypes.c_char_p]
_X11.XDefaultScreen.argtypes = [DisplayPtr]
_X11.XDefaultScreen.restype = ctypes.c_int
_X11.XRootWindow.argtypes = [DisplayPtr, ctypes.c_int]
_X11.XRootWindow.restype = Window
_X11.XDefaultColormap.argtypes = [DisplayPtr, ctypes.c_int]
_X11.XDefaultColormap.restype = Colormap
_X11.XCreateSimpleWindow.argtypes = [
    DisplayPtr,
    Window,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_uint,
    ctypes.c_uint,
    ctypes.c_uint,
    ctypes.c_ulong,
    ctypes.c_ulong,
]
_X11.XCreateSimpleWindow.restype = Window
_X11.XMapWindow.argtypes = [DisplayPtr, Window]
_X11.XUnmapWindow.argtypes = [DisplayPtr, Window]
_X11.XDestroyWindow.argtypes = [DisplayPtr, Window]
_X11.XMoveResizeWindow.argtypes = [
    DisplayPtr,
    Window,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_uint,
    ctypes.c_uint,
]
_X11.XFlush.argtypes = [DisplayPtr]
_X11.XSync.argtypes = [DisplayPtr, ctypes.c_int]
_X11.XStoreName.argtypes = [DisplayPtr, Window, ctypes.c_char_p]
_X11.XInternAtom.argtypes = [DisplayPtr, ctypes.c_char_p, ctypes.c_int]
_X11.XInternAtom.restype = Atom
_X11.XChangeProperty.argtypes = [
    DisplayPtr,
    Window,
    Atom,
    Atom,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_int,
]
_X11.XSetInputFocus.argtypes = [DisplayPtr, Window, ctypes.c_int, ctypes.c_ulong]
_X11.XCloseDisplay.argtypes = [DisplayPtr]
_X11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
_X11.XSetErrorHandler.restype = ctypes.c_void_p
_X11.XSelectInput.argtypes = [DisplayPtr, Window, ctypes.c_long]
_X11.XClearWindow.argtypes = [DisplayPtr, Window]
_X11.XSetWindowBackground.argtypes = [DisplayPtr, Window, ctypes.c_ulong]
_X11.XQueryTree.argtypes = [
    DisplayPtr,
    Window,
    ctypes.POINTER(Window),
    ctypes.POINTER(Window),
    ctypes.POINTER(ctypes.POINTER(Window)),
    ctypes.POINTER(ctypes.c_uint),
]
_X11.XQueryTree.restype = ctypes.c_int
_X11.XFree.argtypes = [ctypes.c_void_p]


_X11.XReparentWindow.argtypes = [
    DisplayPtr,
    Window,
    Window,
    ctypes.c_int,
    ctypes.c_int,
]
_X11.XRaiseWindow.argtypes = [DisplayPtr, Window]
_X11.XGetGeometry.argtypes = [
    DisplayPtr,
    Window,
    ctypes.POINTER(Window),
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_uint),
    ctypes.POINTER(ctypes.c_uint),
    ctypes.POINTER(ctypes.c_uint),
    ctypes.POINTER(ctypes.c_uint),
]
_X11.XGetGeometry.restype = ctypes.c_int


class XColor(ctypes.Structure):
    _fields_ = [
        ("pixel", ctypes.c_ulong),
        ("red", ctypes.c_ushort),
        ("green", ctypes.c_ushort),
        ("blue", ctypes.c_ushort),
        ("flags", ctypes.c_char),
        ("pad", ctypes.c_char),
    ]


_X11.XAllocColor.argtypes = [DisplayPtr, Colormap, ctypes.POINTER(XColor)]
_X11.XAllocColor.restype = ctypes.c_int


class XSetWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("background_pixmap", ctypes.c_ulong),
        ("background_pixel", ctypes.c_ulong),
        ("border_pixmap", ctypes.c_ulong),
        ("border_pixel", ctypes.c_ulong),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("cursor", ctypes.c_ulong),
    ]


_X11.XChangeWindowAttributes.argtypes = [
    DisplayPtr,
    Window,
    ctypes.c_ulong,
    ctypes.POINTER(XSetWindowAttributes),
]

CWOverrideRedirect = 1 << 9
PropModeReplace = 0
XA_CARDINAL = 6  # standard atom number; also interned below
XA_ATOM = 4


def _noop_error_handler(_display, _event):
    """Swallow X11 protocol errors so a dead window never kills the helper."""
    return 0


_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, DisplayPtr, ctypes.c_void_p)(
    _noop_error_handler
)


@dataclass
class FrameSpec:
    """One tracked outline frame."""

    note_id: str
    x11_id: int
    rgb: tuple[int, int, int]
    opacity: float
    thickness: int


class X11Display:
    """Thin owner for the X connection + color cache."""

    def __init__(self) -> None:
        """Open the X11 display and cache the screen, root, colormap, and atoms."""
        self.dpy = _X11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("XOpenDisplay failed")
        _X11.XSetErrorHandler(_ERROR_HANDLER)
        self.screen = _X11.XDefaultScreen(self.dpy)
        self.root = _X11.XRootWindow(self.dpy, self.screen)
        self.cmap = _X11.XDefaultColormap(self.dpy, self.screen)
        self._pixels: dict[tuple[int, int, int], int] = {}
        self.atom_net_wm_state = _X11.XInternAtom(
            self.dpy, b"_NET_WM_STATE", False
        )
        self.atom_skip_taskbar = _X11.XInternAtom(
            self.dpy, b"_NET_WM_STATE_SKIP_TASKBAR", False
        )
        self.atom_skip_pager = _X11.XInternAtom(
            self.dpy, b"_NET_WM_STATE_SKIP_PAGER", False
        )
        self.atom_opacity = _X11.XInternAtom(
            self.dpy, b"_NET_WM_WINDOW_OPACITY", False
        )
        self.atom_cardinal = _X11.XInternAtom(self.dpy, b"CARDINAL", False)
        self.atom_atom = _X11.XInternAtom(self.dpy, b"ATOM", False)

    def pixel_for(self, rgb: tuple[int, int, int]) -> int:
        """Allocate (and cache) a colormap pixel for an RGB triple."""
        if rgb in self._pixels:
            return self._pixels[rgb]
        col = XColor()
        r, g, b = rgb
        col.red = int(r) * 257
        col.green = int(g) * 257
        col.blue = int(b) * 257
        col.flags = 0x07
        if not _X11.XAllocColor(self.dpy, self.cmap, ctypes.byref(col)):
            # Fallback: pack 24-bit (may be wrong on weird visuals but rare).
            pixel = (int(r) << 16) | (int(g) << 8) | int(b)
        else:
            pixel = int(col.pixel)
        self._pixels[rgb] = pixel
        return pixel

    def create_strip(self, rgb: tuple[int, int, int], opacity: float) -> int:
        """Create an unmapped override-redirect strip; map only from ``place``.

        Mapping at 1×1 before geometry is known left visible dots at (0,0) when
        Super+T / workspace checks deferred placement — that looked like broken
        outlines. Strips stay unmapped until ``place`` has a real frame.
        """
        pixel = self.pixel_for(rgb)
        win = _X11.XCreateSimpleWindow(
            self.dpy,
            self.root,
            0,
            0,
            1,
            1,
            0,
            0,
            pixel,
        )
        attrs = XSetWindowAttributes()
        attrs.override_redirect = 1
        _X11.XChangeWindowAttributes(
            self.dpy, win, CWOverrideRedirect, ctypes.byref(attrs)
        )
        _X11.XStoreName(self.dpy, win, b"phrase-outline-strip")
        self._set_skip_hints(win)
        self._set_opacity(win, opacity)
        # Intentionally NOT mapped here — place() maps after sizing.
        _X11.XFlush(self.dpy)
        return int(win)

    def _set_skip_hints(self, win: int) -> None:
        """Hide strips from taskbar/pager without forcing global ABOVE state.

        ``_NET_WM_STATE_ABOVE`` kept outlines painted over unrelated windows
        that covered the terminal; occlusion is handled by reparenting each
        strip into the terminal's frame (children stack with their parent).
        """
        atoms = (Atom * 2)(self.atom_skip_taskbar, self.atom_skip_pager)
        _X11.XChangeProperty(
            self.dpy,
            win,
            self.atom_net_wm_state,
            self.atom_atom,
            32,
            PropModeReplace,
            ctypes.cast(atoms, ctypes.c_void_p),
            2,
        )

    def parent_of(self, win: int) -> int | None:
        """Return the X11 parent of ``win`` via ``XQueryTree``, or None."""
        root_ret = Window(0)
        parent_ret = Window(0)
        children = ctypes.POINTER(Window)()
        count = ctypes.c_uint(0)
        status = _X11.XQueryTree(
            self.dpy,
            Window(int(win)),
            ctypes.byref(root_ret),
            ctypes.byref(parent_ret),
            ctypes.byref(children),
            ctypes.byref(count),
        )
        if children:
            _X11.XFree(children)
        if not status:
            return None
        return int(parent_ret.value)

    def window_exists(self, win: int) -> bool:
        """Return whether ``win`` still exists on this X11 connection.

        Mutter can discard foreign child windows while an off-workspace frame
        is unmapped. ``XQueryTree`` gives a cheap validity probe that uses the
        helper's non-fatal X error handler for already-destroyed window IDs.

        Args:
            win: X11 window ID to probe.

        Returns:
            True when the window still has a queryable parent.
        """
        return bool(win) and self.parent_of(int(win)) is not None

    def toplevel_ancestor(self, win: int) -> int | None:
        """Return the child-of-root frame ancestor of a client window."""
        return resolve_toplevel_ancestor(int(win), int(self.root), self.parent_of)

    def window_geometry(self, win: int) -> tuple[int, int, int, int] | None:
        """Return ``win``'s (x, y, w, h) relative to its parent, or None."""
        root_ret = Window(0)
        x = ctypes.c_int(0)
        y = ctypes.c_int(0)
        w = ctypes.c_uint(0)
        h = ctypes.c_uint(0)
        border = ctypes.c_uint(0)
        depth = ctypes.c_uint(0)
        status = _X11.XGetGeometry(
            self.dpy,
            Window(int(win)),
            ctypes.byref(root_ret),
            ctypes.byref(x),
            ctypes.byref(y),
            ctypes.byref(w),
            ctypes.byref(h),
            ctypes.byref(border),
            ctypes.byref(depth),
        )
        if not status:
            return None
        return (int(x.value), int(y.value), int(w.value), int(h.value))

    def reparent(self, win: int, parent: int, x: int, y: int) -> None:
        """Make ``win`` a child of ``parent`` at parent-relative (x, y).

        Child windows stack *with* their parent, so strips parented into the
        terminal's frame can never paint over other windows — mutter restacks
        toplevels against each other and would otherwise keep floating
        root-level override-redirect strips above every frame.
        """
        _X11.XReparentWindow(
            self.dpy, Window(int(win)), Window(int(parent)), int(x), int(y)
        )

    def _set_opacity(self, win: int, opacity: float) -> None:
        """Set ``_NET_WM_WINDOW_OPACITY`` on a strip window, clamped to 0.2-1.0."""
        alpha = max(0.2, min(1.0, float(opacity)))
        value = ctypes.c_ulong(int(round(alpha * 0xFFFFFFFF)))
        _X11.XChangeProperty(
            self.dpy,
            win,
            self.atom_opacity,
            self.atom_cardinal,
            32,
            PropModeReplace,
            ctypes.byref(value),
            1,
        )

    def place(
        self,
        win: int,
        x: int,
        y: int,
        w: int,
        h: int,
        rgb: tuple[int, int, int],
        opacity: float,
        parent: int | None = None,
    ) -> None:
        """Move/resize one strip and refresh color/parenting.

        Args:
            win: Strip window id.
            x: Left edge. Parent-relative when ``parent`` is given, otherwise
                root coordinates.
            y: Top edge (same coordinate space as ``x``).
            w: Strip width in pixels.
            h: Strip height in pixels.
            rgb: Strip color.
            opacity: Strip opacity (0.2–1.0).
            parent: Terminal frame window to adopt the strip into. Children
                clip and stack *with* their parent, so anything covering the
                terminal covers the outline too. ``None`` leaves the strip a
                root child (mapped only; never force-raised).
        """
        pixel = self.pixel_for(rgb)
        _X11.XSetWindowBackground(self.dpy, win, pixel)
        if parent is not None:
            self.reparent(win, parent, x, y)
        _X11.XMoveResizeWindow(
            self.dpy,
            win,
            int(x),
            int(y),
            max(1, int(w)),
            max(1, int(h)),
        )
        _X11.XClearWindow(self.dpy, win)
        self._set_skip_hints(win)
        self._set_opacity(win, opacity)
        _X11.XMapWindow(self.dpy, win)
        _X11.XRaiseWindow(self.dpy, win)  # top among the frame's own children
        _X11.XFlush(self.dpy)

    def destroy(self, win: int) -> None:
        """Destroy one strip window and flush the X11 connection."""
        _X11.XDestroyWindow(self.dpy, win)
        _X11.XFlush(self.dpy)

    def close(self) -> None:
        """Close the X11 display connection."""
        _X11.XCloseDisplay(self.dpy)


class OutlineFrameHost:
    """Four solid X11 strips for one note."""

    EDGES = ("top", "bottom", "left", "right")

    def __init__(self, display: X11Display, spec: FrameSpec) -> None:
        """Create the four edge strip windows for one note's frame.

        Args:
            display: Shared X11 display wrapper.
            spec: Initial color, opacity, and thickness for the frame.
        """
        self.display = display
        self.spec = spec
        self.wins: dict[str, int] = {
            name: display.create_strip(spec.rgb, spec.opacity) for name in self.EDGES
        }
        self.last_frame: tuple[int, int, int, int] | None = None
        # Full last-applied appearance (geometry + color + parent). Used to
        # skip X11 re-clear/raise on stable poll ticks (green DONE flash).
        self.last_place_key: OutlinePlaceKey | None = None
        self._warned_no_sibling = False

    def update_spec(self, spec: FrameSpec) -> None:
        """Replace the frame's appearance spec; applied on the next ``place`` call."""
        self.spec = spec

    def _recover_missing_strips(self) -> bool:
        """Recreate strip windows discarded with an off-workspace WM frame.

        Returns:
            True when at least one stale or missing strip was recreated.
        """
        missing = [
            name
            for name in self.EDGES
            if not self.display.window_exists(self.wins.get(name, 0))
        ]
        if not missing:
            return False
        for name in missing:
            self.wins[name] = self.display.create_strip(
                self.spec.rgb, self.spec.opacity
            )
        self.last_frame = None
        self.last_place_key = None
        LOGGER.warning(
            "recreated missing outline strips note=%s x11_id=%#x edges=%s",
            self.spec.note_id,
            self.spec.x11_id,
            ",".join(missing),
        )
        return True

    def place(self, x: int, y: int, width: int, height: int) -> None:
        """Size and show the four edge strips for this frame.

        Skips X11 reparent/MoveResize/Clear/Map/Raise when the desired
        geometry, color, opacity, thickness, and parent match
        ``last_place_key`` (see :func:`outline_place_needed`). Re-places on
        first show, hide recovery, phase color change, or real geometry move.

        Args:
            x: Terminal frame left edge in root coordinates.
            y: Terminal frame top edge in root coordinates.
            width: Terminal frame width in pixels.
            height: Terminal frame height in pixels.
        """
        # Inside the frame: Super+T packs windows edge-to-edge; outside strips
        # spill into neighbors and look like a broken double border.
        rects = edge_strip_rects(
            x, y, width, height, self.spec.thickness, outside=False
        )
        if not rects:
            self.hide()
            return
        # Reparented X11 children can disappear when Mutter unmaps the frame
        # on a workspace switch. Probe before the cached-place early return so
        # a terminal never remains permanently outline-less after coming back.
        self._recover_missing_strips()
        # Adopt every strip into the terminal's frame window. Children move,
        # clip and stack with their parent, so windows/UI covering the
        # terminal always cover the outline (no bleed-through), and the WM
        # can never restack a strip independently.
        parent = self.display.toplevel_ancestor(self.spec.x11_id)
        offset = (
            self.display.window_geometry(parent) if parent is not None else None
        )
        place_parent = parent if offset is not None else None
        desired = OutlinePlaceKey(
            frame=(int(x), int(y), int(width), int(height)),
            rgb=tuple(self.spec.rgb),  # type: ignore[arg-type]
            opacity=float(self.spec.opacity),
            thickness=int(self.spec.thickness),
            parent=int(place_parent) if place_parent is not None else None,
        )
        if not outline_place_needed(self.last_place_key, desired):
            # Stable DONE (etc.) poll tick: leave strips alone so the bottom
            # edge does not flash against the tmux status bar.
            return
        if parent is None and not self._warned_no_sibling:
            self._warned_no_sibling = True
            LOGGER.warning(
                "no frame ancestor for note=%s x11_id=%#x; "
                "strips left unparented (root children)",
                self.spec.note_id,
                self.spec.x11_id,
            )
        LOGGER.debug(
            "outline place note=%s frame=%s rgb=%s parent=%s",
            self.spec.note_id,
            desired.frame,
            desired.rgb,
            desired.parent,
        )
        for name, (sx, sy, sw, sh) in rects.items():
            if parent is not None and offset is not None:
                sx, sy = sx - offset[0], sy - offset[1]
            self.display.place(
                self.wins[name],
                sx,
                sy,
                sw,
                sh,
                self.spec.rgb,
                self.spec.opacity,
                parent=place_parent,
            )
        self.last_frame = desired.frame
        self.last_place_key = desired

    def hide(self) -> None:
        """Unmap all four strips and forget the last placement state."""
        for win in self.wins.values():
            _X11.XUnmapWindow(self.display.dpy, win)
        _X11.XFlush(self.display.dpy)
        self.last_frame = None
        self.last_place_key = None

    def destroy(self) -> None:
        """Destroy all four strips and clear cached placement state."""
        for win in self.wins.values():
            self.display.destroy(win)
        self.wins.clear()
        self.last_frame = None
        self.last_place_key = None


def read_window_geometry(x11_id: int) -> tuple[int, int, int, int] | None:
    """Return the **visible** window box ``(x, y, w, h)`` for outlining.

    Uses the client Absolute size expanded only by ``_NET_FRAME_EXTENTS``
    (titlebar). Does **not** use the WM reparent parent box — that includes
    CSD drop shadows and makes Super+T outlines look loose / spilled into
    neighboring tiles.
    """
    if not x11_id:
        return None
    frame = _geometry_from_client_and_frame_extents(x11_id)
    if frame is not None:
        return frame
    return _geometry_from_xdotool_and_extents(x11_id)


def _parse_xwininfo_fields(text: str) -> dict[str, int]:
    """Parse Absolute/Relative/Width/Height integers from xwininfo output."""
    fields: dict[str, int] = {}
    for line in (text or "").splitlines():
        stripped = line.strip()
        for key, prefix in (
            ("abs_x", "Absolute upper-left X:"),
            ("abs_y", "Absolute upper-left Y:"),
            ("rel_x", "Relative upper-left X:"),
            ("rel_y", "Relative upper-left Y:"),
            ("width", "Width:"),
            ("height", "Height:"),
        ):
            if stripped.startswith(prefix):
                try:
                    fields[key] = int(stripped.split(":", 1)[1].strip())
                except ValueError:
                    pass
    return fields


def _parse_parent_window_id(tree_text: str) -> str | None:
    """Return the parent window id token from ``xwininfo -tree`` output."""
    for line in (tree_text or "").splitlines():
        if "Parent window id:" not in line:
            continue
        # e.g. '  Parent window id: 0x800031 "title"'
        parts = line.split("Parent window id:", 1)[1].strip().split()
        if parts:
            return parts[0]
    return None


def read_frame_extents(x11_id: int) -> tuple[int, int, int, int]:
    """Return ``(left, right, top, bottom)`` from ``_NET_FRAME_EXTENTS``.

    Missing/unreadable property → ``(0, 0, 0, 0)`` so the client box is used
    as-is (still better than the shadow parent box).
    """
    try:
        prop = subprocess.run(
            ["xprop", "-id", str(int(x11_id)), "_NET_FRAME_EXTENTS"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0, 0, 0, 0
    if prop.returncode != 0 or "=" not in (prop.stdout or ""):
        return 0, 0, 0, 0
    raw = prop.stdout.split("=", 1)[1]
    nums: list[int] = []
    for token in raw.replace(",", " ").split():
        try:
            nums.append(int(token))
        except ValueError:
            continue
    if len(nums) < 4:
        return 0, 0, 0, 0
    left, right, top, bottom = (max(0, int(v)) for v in nums[:4])
    return left, right, top, bottom


def _geometry_from_client_and_frame_extents(
    x11_id: int,
) -> tuple[int, int, int, int] | None:
    """Client Absolute + size, expanded only by ``_NET_FRAME_EXTENTS``.

    This hugs the visible window (titlebar + client) without CSD drop shadows
    that inflate the WM reparent parent and look wrong after Super+T.
    """
    xwininfo = shutil.which("xwininfo")
    if not xwininfo:
        return None
    wid = str(int(x11_id))
    try:
        client = subprocess.run(
            [xwininfo, "-id", wid],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if client.returncode != 0:
        return None
    fields = _parse_xwininfo_fields(client.stdout or "")
    if not all(k in fields for k in ("abs_x", "abs_y", "width", "height")):
        return None
    left, right, top, bottom = read_frame_extents(x11_id)
    return frame_geometry_from_client_and_extents(
        fields["abs_x"],
        fields["abs_y"],
        fields["width"],
        fields["height"],
        left=left,
        right=right,
        top=top,
        bottom=bottom,
    )


def _geometry_from_xdotool_and_extents(
    x11_id: int,
) -> tuple[int, int, int, int] | None:
    """Return ``(x, y, w, h)`` from xdotool plus frame extents, or None on failure."""
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return None
    try:
        result = subprocess.run(
            [xdotool, "getwindowgeometry", "--shell", str(int(x11_id))],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    values: dict[str, int] = {}
    for line in (result.stdout or "").splitlines():
        if "=" not in line:
            continue
        key, raw = line.split("=", 1)
        try:
            values[key.strip()] = int(raw.strip())
        except ValueError:
            continue
    try:
        cx, cy = values["X"], values["Y"]
        cw, ch = values["WIDTH"], values["HEIGHT"]
    except KeyError:
        return None
    # xdotool X/Y can include client offsets inconsistently; still expand by
    # EWMH extents only (never the shadow parent box).
    left, right, top, bottom = read_frame_extents(x11_id)
    return frame_geometry_from_client_and_extents(
        cx, cy, cw, ch, left=left, right=right, top=top, bottom=bottom
    )


def read_window_desktop(x11_id: int) -> int | None:
    """Return the 0-based virtual desktop of an X11 window, or None.

    Uses ``xdotool get_desktop_for_window`` (EWMH ``_NET_WM_DESKTOP``).
    """
    if not x11_id:
        return None
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return None
    try:
        result = subprocess.run(
            [xdotool, "get_desktop_for_window", str(int(x11_id))],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        return int(text)
    except ValueError:
        return None


def read_current_desktop() -> int | None:
    """Return the 0-based currently viewed virtual desktop, or None."""
    xdotool = shutil.which("xdotool")
    if not xdotool:
        return None
    try:
        result = subprocess.run(
            [xdotool, "get_desktop"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip()
    try:
        return int(text)
    except ValueError:
        return None


class OutlineHelperApp:
    """Stdin protocol loop (no GTK)."""

    def __init__(self) -> None:
        """Open the X11 display and start with no frames and no cached desktop."""
        self.display = X11Display()
        self.frames: dict[str, OutlineFrameHost] = {}
        self._current_desktop_cache: int | None = None

    def run(self) -> int:
        """Block on stdin + geometry poll until QUIT/EOF."""
        stdin_fd = sys.stdin.fileno()
        buffer = ""
        last_poll = 0.0
        while True:
            now = time.monotonic()
            if now - last_poll >= POLL_SECONDS:
                self._poll_geometries()
                last_poll = now
            # Wait only until the next poll is due — never a 50ms floor that
            # would cap a 120 Hz outline path at ~20 Hz.
            timeout = outline_select_timeout(
                POLL_SECONDS, time.monotonic() - last_poll
            )
            ready, _, _ = select.select([stdin_fd], [], [], timeout)
            if ready:
                chunk = os.read(stdin_fd, 4096)
                if not chunk:
                    break
                buffer += chunk.decode("utf-8", errors="replace")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    if self._handle_line(line.rstrip("\r")):
                        self._shutdown()
                        return 0
        self._shutdown()
        return 0

    def _handle_line(self, line: str) -> bool:
        """Handle one protocol line. Return True to quit."""
        parts = line.strip().split()
        if not parts:
            return False
        cmd = parts[0].upper()
        if cmd == "QUIT":
            return True
        if cmd == "CLEAR":
            for host in list(self.frames.values()):
                host.destroy()
            self.frames.clear()
            return False
        if cmd == "REMOVE" and len(parts) >= 2:
            host = self.frames.pop(parts[1], None)
            if host is not None:
                host.destroy()
            return False
        if cmd == "UPSERT" and len(parts) >= 8:
            note_id = parts[1]
            try:
                x11_id = int(parts[2], 0)
                r = max(0, min(255, int(parts[3])))
                g = max(0, min(255, int(parts[4])))
                b = max(0, min(255, int(parts[5])))
                opacity = max(0.2, min(1.0, float(parts[6])))
                thickness = max(1, min(24, int(parts[7])))
            except ValueError:
                return False
            spec = FrameSpec(
                note_id=note_id,
                x11_id=x11_id,
                rgb=(r, g, b),
                opacity=opacity,
                thickness=thickness,
            )
            host = self.frames.get(note_id)
            if host is None:
                host = OutlineFrameHost(self.display, spec)
                self.frames[note_id] = host
            else:
                host.update_spec(spec)
            self._place_host(host)
        return False

    def _place_host(self, host: OutlineFrameHost) -> bool:
        """Show strips only when the terminal's workspace is the current one.

        Override-redirect strips bypass the WM, so without this check they
        stay visible on every virtual desktop (and look like they "leaked" to
        another workspace/monitor session).

        Returns:
            True when the frame geometry jumped (Super+T-sized retile).
        """
        geom = read_window_geometry(host.spec.x11_id)
        if geom is None:
            host.hide()
            return False
        window_desktop = read_window_desktop(host.spec.x11_id)
        current_desktop = self._current_desktop_cache
        if current_desktop is None:
            current_desktop = read_current_desktop()
            self._current_desktop_cache = current_desktop
        if not outline_visible_on_workspace(window_desktop, current_desktop):
            host.hide()
            return False
        jumped = geometry_delta_large(host.last_frame, geom)
        host.place(*geom)
        return jumped

    def _poll_geometries(self) -> None:
        """Re-sample every frame's window geometry and re-place strips that moved."""
        # Refresh current desktop each poll so workspace switches hide strips.
        self._current_desktop_cache = read_current_desktop()
        jumped = False
        for host in list(self.frames.values()):
            if self._place_host(host):
                jumped = True
        # Super+T move_resize_frame batches: immediately re-sample once so
        # strips catch the settled frame without waiting another full poll.
        if jumped:
            for host in list(self.frames.values()):
                self._place_host(host)

    def _shutdown(self) -> None:
        """Destroy every frame and close the X11 display before exit."""
        for host in list(self.frames.values()):
            host.destroy()
        self.frames.clear()
        self.display.close()


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ACC outline helper script."""
    del argv
    return OutlineHelperApp().run()


if __name__ == "__main__":
    raise SystemExit(main())
