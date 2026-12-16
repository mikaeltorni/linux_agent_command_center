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

    UPSERT <note_id> <x11_window_id> <r> <g> <b> <opacity> <thickness> [completion_iso]
    LABEL <note_id> <r> <g> <b> <deadline_epoch> <base64 prefix> [preferred fallback]
    LABEL <note_id> -
    CLICKABLE <note_id> 0|1
    AGE <note_id> <r> <g> <b> <since_epoch>
    AGE <note_id> -
    TAGS <note_id> <r> <g> <b> <base64 names>
    TAGS <note_id> -
    WORKFLOW <note_id> <base64 project-or-plan-path>
    WORKFLOW <note_id> -
    REMOVE <note_id>
    CLEAR
    QUIT

``LABEL`` owns the terminal's single top-left status banner. It can carry a
static ``CXn`` account identity (deadline 0), a rate-limit countdown, or both
as one composed prefix. ``CLICKABLE`` makes that banner's window accept a
left-click (passive grab; plain or Alt-modified, always only this console),
persist the session's next Codex failover target, and update the banner
locally; a right-click toggles the session's
forever-cycling failover instead, marked by a trailing ``∞`` on the badge and
a purple square outline around the teal background. ``AGE`` owns the grey
top-right "last activity"
label, right-aligned but kept clear of the window's minimize/maximize/close
buttons. ``TAGS`` owns a separate box immediately left of that age label
with the linked note's catalog display names; an empty/cleared spec takes
no width. LABEL and AGE carry an absolute instant only: countdowns and
``N ago`` tokens are re-rendered on the helper's own poll, so the tracker
does not push a new line every second.
The optional UPSERT completion timestamp queues one white breathing glow
for the first visible display. Its alpha is blended into the strip pixels because
Mutter ignores opacity properties on child windows. Focus consumes the glow;
unchanged completion timestamps never replay it.

``WORKFLOW`` selects a project-local plan or one session's own plan file. The
helper reads it on its own poll and draws the checklist below the controls.

The workspace number badge in the top-left corner (its own box, left of the
``LABEL`` banner) has no protocol verb: the helper numbers its own frames
``1..N`` per workspace from the geometry it already polls, using the shared
row-major rule in :mod:`acc_window_grid`. Retiling or moving a terminal to
another workspace therefore renumbers the badges on the next poll.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import ctypes.util
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from collections import Counter
from session_skills import workflow_skill_reads
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Any, Callable

# Flat script layout: installed next to kitty_outline.py under ACC bin_dir.
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from kitty_outline import (  # type: ignore
    OUTLINE_OPACITY,
    OUTLINE_THICKNESS,
    ready_glow_profile,
    ReadyGlow,
    OutlinePlaceKey,
    banner_box_x,
    edge_strip_rects,
    frame_geometry_from_client_and_extents,
    geometry_delta_large,
    outline_place_needed,
    outline_poll_seconds,
    outline_select_timeout,
    outline_visible_on_workspace,
    parse_xrandr_max_refresh_hz,
    resolve_toplevel_ancestor,
    titlebar_button_zone_px,
)

from acc_window_grid import (  # type: ignore
    MonitorRect,
    assign_monitor_ranks,
    assign_workspace_indexes,
    grid_windows_from_samples,
)

from acc_window_index import (  # type: ignore
    IndexedWindow,
    publish_window_index,
    window_index_path,
)
from acc_cli_windows import (  # type: ignore
    assign_present_cli_window_ids,
    cx_indicator_token,
    paint_cli_window_id,
    publish_cli_window_ids,
)
from agent_task_estimation import read_plan_estimate
from workflow_code_summaries import read_workflow_code_summaries
from agent_workflow_status import (  # type: ignore
    AWAITING_WORKFLOW_LABEL,
    INVESTIGATE_PHASE,
    WorkflowTask,
    WorkflowMicrostep,
    WorkflowProgress,
    read_workflow_progress,
    workflow_file_signature,
    workflow_current_code_step,
    workflow_feature_numbers,
    workflow_phase_order,
    STAGE_LABELS,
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

try:
    from rate_limit_timer import cli_banner_identity, timer_text  # type: ignore
except ImportError:  # pragma: no cover - banner disabled without the module
    cli_banner_identity = lambda identity, _target, _forever: identity

    def timer_text(prefix: str, deadline: int, now: float | None = None) -> str:
        """Fallback banner text when the rate-limit module is unavailable."""
        del deadline, now
        return prefix


try:
    from agent_activity_age import (  # type: ignore
        ACTIVITY_AGE_RGB,
        activity_age_text,
        format_age_with_commit_counts,
        format_run_timer,
        run_timer_text,
        task_estimate_label,
    )
except ImportError:  # pragma: no cover - age label disabled without the module
    ACTIVITY_AGE_RGB = (0x7D, 0x82, 0x8C)
    format_age_with_commit_counts = lambda token, *_counts: token

    def task_estimate_label(row: dict) -> str:
        """Hide forecasts when the shared numeric-label formatter is unavailable.

        Parameters: row - published metadata unavailable to the optional formatter.
        Returns: empty display text.
        """
        print(f"row={row}")
        print("")
        return ""

    def activity_age_text(since: int, now: float | None = None) -> str:
        """Fallback age text when the shared activity module is unavailable."""
        del since, now
        return ""

    def run_timer_text(since: int, now: float | None = None) -> str:
        """Fallback run timer when the shared activity module is unavailable."""
        del since, now
        return ""

    def format_run_timer(seconds: int) -> str:
        """Fallback queued-reset timer when the shared module is unavailable."""
        return "" if seconds < 0 else str(int(seconds))


DEFAULT_THICKNESS = OUTLINE_THICKNESS
DEFAULT_OPACITY = OUTLINE_OPACITY

# --- rate-limit countdown banner --------------------------------------------
# A single small strip pinned to the top-left corner of the terminal, painted by
# the same helper (and inside the same frame parent) as the outline so it moves,
# clips, and occludes with the window exactly like the borders do.
BANNER_FONT_CANDIDATES = (
    "DejaVu Sans Mono:bold:size=10",
    "monospace:bold:size=10",
    "sans:bold:size=10",
)
BANNER_BG_RGB = (0x14, 0x14, 0x18)
CODEX_FAILOVER_BG_RGB = (0x0D, 0x39, 0x35)
CLI_FAILOVER_BG_RGB = {
    "CX": (0x21, 0x36, 0x68),
    "VB": (0x55, 0x2C, 0x15),
    "CC": (0x54, 0x26, 0x3B),
    "GK": (0x35, 0x2D, 0x4C),
    "OC": (0x27, 0x39, 0x21),
    "OA": (0x4B, 0x39, 0x18),
}
# Purple square outline drawn around a teal failover badge while the
# session's forever-cycling mode is on (right-click on the banner).
CODEX_FAILOVER_FOREVER_RGB = (0x9B, 0x59, 0xF0)
FAILOVER_OUTLINE_THICKNESS = 2
CX_PRIORITY_UNDERLINE_RGB = (0x38, 0xD6, 0xC6)
UNPUSHED_COUNT_RGB = (94, 234, 174)
BEHIND_COUNT_RGB = (255, 184, 92)
REVIEW_BACKGROUND_RGB = (141, 27, 38)
BANNER_OPACITY = 0.92
BANNER_PAD_X = 10
BANNER_PAD_Y = 3
# X11 ParentRelative. A 24-bit glyph with this pixmap cannot reparent into
# the 32-bit terminal frame (BadMatch), so the window-id path must not use it.
PARENT_RELATIVE_PIXMAP = 1
# A channel above this value is the white digit. Titlebar gray stays outside.
GLYPH_INK_MIN_CHANNEL = 64
Z_PIXMAP = 2
ALL_PLANES = (1 << 32) - 1
SHAPE_BOUNDING = 0
SHAPE_SET = 0


def window_id_uses_parent_relative() -> bool:
    """Say whether the window-id glyph may use a ParentRelative background.

    Parameters: none.

    Returns: False. That pixmap keeps the digits on the root instead of the frame.
    """
    print("parameters=none")
    print(False)
    return False


def pixel_is_glyph_ink(pixel: int) -> bool:
    """Return whether one X pixel belongs to the white window-id digit.

    Parameters: pixel - packed X pixel value.

    Returns: True when any channel is bright enough to be the digit.
    """
    print(f"pixel={pixel}")
    if isinstance(pixel, bool):
        print(False)
        return False
    try:
        value = int(pixel)
    except (TypeError, ValueError):
        print(False)
        return False
    bright = (
        ((value >> 16) & 255) > GLYPH_INK_MIN_CHANNEL
        or ((value >> 8) & 255) > GLYPH_INK_MIN_CHANNEL
        or (value & 255) > GLYPH_INK_MIN_CHANNEL
    )
    print(bright)
    return bright


def glyph_ink_bitmap(width: int, height: int, bright: Any) -> bytes:
    """Pack digit pixels into an LSB-first X bitmap.

    Parameters: width - bitmap width in pixels; height - bitmap height in
        pixels; bright - row-major truth values, True where the digit shows.

    Returns: packed bitmap bytes for XCreateBitmapFromData, or empty bytes
        when the size is not a real bitmap.
    """
    print(f"width={width} height={height} bright={bright}")
    if isinstance(width, bool) or isinstance(height, bool):
        print(b"")
        return b""
    try:
        columns = int(width)
        rows = int(height)
    except (TypeError, ValueError):
        print(b"")
        return b""
    if columns <= 0 or rows <= 0:
        print(b"")
        return b""
    stride = (columns + 7) // 8
    bits = bytearray(stride * rows)
    row_values = list(bright) if bright is not None else []
    for y in range(rows):
        for x in range(columns):
            index = y * columns + x
            if index < len(row_values) and row_values[index]:
                bits[y * stride + (x // 8)] |= 1 << (x % 8)
    result = bytes(bits)
    print(result)
    return result
# Workspace number badge: its own box in the same top-left corner, drawn left
# of the CX/rate-limit banner with a small gap so the two read as two separate
# markers instead of one run-on strip.
INDEX_BADGE_RGB = (0xE8, 0xEC, 0xF4)
INDEX_BADGE_GAP_X = 6
# Gap between the tags box and the age box so they read as two markers.
TAGS_GAP_X = 6
WORKFLOW_PANEL_TOP = 62
WORKFLOW_TEXT_OFFSET = 14
WORKFLOW_LIST_PREVIEW_LIMIT = 3
# Repaint cadence for an unchanged banner: cheap insurance against losing
# content to an expose (strips select no events) without redrawing at the
# outline's monitor-refresh poll rate.
BANNER_REDRAW_SECONDS = 1.0


def plan_window_id_paint(
    display_id: int | None,
    *,
    banner_box: tuple[int, int, int, int] | None,
    cx_text: str | None,
    cx_text_width: int,
    pad_x: int,
    pad_y: int = 0,
):
    """Plan the white window-id digits beside one identity indicator.

    Parameters: display_id - permanent numeric window id, or None; banner_box - chip
        or badge-edge box the digits sit against; cx_text - banner text that
        may start with CXn; cx_text_width - pixel width of that token; pad_x -
        horizontal padding that must stay behind the digits; pad_y - vertical
        padding that lines the digits up with the indicator text.

    Returns: the unfilled white paint, or None when the window has no id.
    """
    print(
        f"display_id={display_id} banner_box={banner_box} cx_text={cx_text} "
        f"cx_text_width={cx_text_width} pad_x={pad_x} pad_y={pad_y}"
    )
    paint = paint_cli_window_id(
        display_id,
        banner_box=banner_box,
        cx_text=cx_text,
        cx_text_width=cx_text_width,
        pad_x=pad_x,
        pad_y=pad_y,
    )
    print(paint)
    return paint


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
_X11.XGetWindowProperty.argtypes = [
    DisplayPtr,
    Window,
    Atom,
    ctypes.c_long,
    ctypes.c_long,
    ctypes.c_int,
    Atom,
    ctypes.POINTER(Atom),
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_void_p),
]
_X11.XGetWindowProperty.restype = ctypes.c_int
_X11.XGetInputFocus.argtypes = [
    DisplayPtr,
    ctypes.POINTER(Window),
    ctypes.POINTER(ctypes.c_int),
]
_X11.XGetInputFocus.restype = ctypes.c_int
_X11.XSetInputFocus.argtypes = [DisplayPtr, Window, ctypes.c_int, ctypes.c_ulong]
_X11.XCloseDisplay.argtypes = [DisplayPtr]
_X11.XSetErrorHandler.argtypes = [ctypes.c_void_p]
_X11.XSetErrorHandler.restype = ctypes.c_void_p
_X11.XSelectInput.argtypes = [DisplayPtr, Window, ctypes.c_long]
_X11.XGrabButton.argtypes = [
    DisplayPtr, ctypes.c_uint, ctypes.c_uint, Window, ctypes.c_int,
    ctypes.c_uint, ctypes.c_int, ctypes.c_int, Window, ctypes.c_ulong,
]
_X11.XUngrabButton.argtypes = [DisplayPtr, ctypes.c_uint, ctypes.c_uint, Window]
BUTTON_PRESS_MASK = 1 << 2
ANY_MODIFIER = 1 << 15
GRAB_MODE_ASYNC = 1
_X11.XClearWindow.argtypes = [DisplayPtr, Window]
_X11.XSetWindowBackground.argtypes = [DisplayPtr, Window, ctypes.c_ulong]
_X11.XSetWindowBackgroundPixmap.argtypes = [DisplayPtr, Window, ctypes.c_ulong]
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

_X11.XDefaultVisual.argtypes = [DisplayPtr, ctypes.c_int]
_X11.XDefaultVisual.restype = ctypes.c_void_p

_X11.XCreateGC.argtypes = [DisplayPtr, Window, ctypes.c_ulong, ctypes.c_void_p]
_X11.XCreateGC.restype = ctypes.c_void_p
_X11.XSetForeground.argtypes = [DisplayPtr, ctypes.c_void_p, ctypes.c_ulong]
_X11.XFillRectangle.argtypes = [
    DisplayPtr, Window, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
    ctypes.c_uint, ctypes.c_uint,
]
_X11.XFreeGC.argtypes = [DisplayPtr, ctypes.c_void_p]
_X11.XDefaultDepth.argtypes = [DisplayPtr, ctypes.c_int]
_X11.XDefaultDepth.restype = ctypes.c_int
_X11.XCreatePixmap.argtypes = [
    DisplayPtr, Window, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
]
_X11.XCreatePixmap.restype = Window
_X11.XFreePixmap.argtypes = [DisplayPtr, Window]
_X11.XGetImage.argtypes = [
    DisplayPtr, Window, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ctypes.c_uint, ctypes.c_ulong, ctypes.c_int,
]
_X11.XGetImage.restype = ctypes.c_void_p
_X11.XGetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
_X11.XGetPixel.restype = ctypes.c_ulong
_X11.XDestroyImage.argtypes = [ctypes.c_void_p]
_X11.XDestroyImage.restype = ctypes.c_int
_X11.XCreateBitmapFromData.argtypes = [
    DisplayPtr, Window, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
]
_X11.XCreateBitmapFromData.restype = Window


# --- optional Xft text bindings (rate-limit banner) --------------------------
# Xft is only needed for the countdown banner. Outlines must keep working on a
# host without libXft, so every binding here is optional and guarded.


class XRenderColor(ctypes.Structure):
    """16-bit RGBA color as XRender/Xft consume it."""

    _fields_ = [
        ("red", ctypes.c_ushort),
        ("green", ctypes.c_ushort),
        ("blue", ctypes.c_ushort),
        ("alpha", ctypes.c_ushort),
    ]


class XftColor(ctypes.Structure):
    """Allocated Xft color (pixel + its XRender color)."""

    _fields_ = [("pixel", ctypes.c_ulong), ("color", XRenderColor)]


class XftFontHeader(ctypes.Structure):
    """Leading, stable fields of ``XftFont`` (metrics only)."""

    _fields_ = [
        ("ascent", ctypes.c_int),
        ("descent", ctypes.c_int),
        ("height", ctypes.c_int),
        ("max_advance_width", ctypes.c_int),
    ]


class XGlyphInfo(ctypes.Structure):
    """Measured extents of a rendered Xft string."""

    _fields_ = [
        ("width", ctypes.c_ushort),
        ("height", ctypes.c_ushort),
        ("x", ctypes.c_short),
        ("y", ctypes.c_short),
        ("xOff", ctypes.c_short),
        ("yOff", ctypes.c_short),
    ]


class XineramaScreenInfo(ctypes.Structure):
    """One head of the X11 desktop layout as Xinerama reports it."""

    _fields_ = [
        ("screen_number", ctypes.c_int),
        ("x_org", ctypes.c_short),
        ("y_org", ctypes.c_short),
        ("width", ctypes.c_short),
        ("height", ctypes.c_short),
    ]


def _load_xinerama() -> Any:
    """Return a configured ``libXinerama`` handle, or None when unavailable.

    Returns:
        ctypes CDLL for libXinerama with argtypes applied, or None when the
        library is missing. Numbering then falls back to one global grid
        instead of a per-monitor one; nothing else in the outline depends on it.
    """
    name = ctypes.util.find_library("Xinerama")
    if not name:
        return None
    try:
        xinerama = ctypes.CDLL(name)
    except OSError:
        return None
    try:
        xinerama.XineramaIsActive.argtypes = [DisplayPtr]
        xinerama.XineramaIsActive.restype = ctypes.c_int
        xinerama.XineramaQueryScreens.argtypes = [
            DisplayPtr,
            ctypes.POINTER(ctypes.c_int),
        ]
        xinerama.XineramaQueryScreens.restype = ctypes.POINTER(XineramaScreenInfo)
    except AttributeError:
        return None
    return xinerama


def _load_xft() -> Any:
    """Return a configured ``libXft`` handle, or None when unavailable.

    Parameters: none.
    Returns: ctypes CDLL with signatures applied, or None when banners cannot use Xft.
    """
    print("parameters=none")
    name = ctypes.util.find_library("Xft")
    if not name:
        print(None)
        return None
    try:
        xft = ctypes.CDLL(name)
    except OSError:
        print(None)
        return None
    try:
        xft.XftFontOpenName.argtypes = [DisplayPtr, ctypes.c_int, ctypes.c_char_p]
        xft.XftFontOpenName.restype = ctypes.POINTER(XftFontHeader)
        xft.XftDrawCreate.argtypes = [
            DisplayPtr,
            Window,
            ctypes.c_void_p,
            Colormap,
        ]
        xft.XftDrawCreate.restype = ctypes.c_void_p
        xft.XftDrawChange.argtypes = [ctypes.c_void_p, Window]
        xft.XftDrawChange.restype = None
        xft.XftDrawDestroy.argtypes = [ctypes.c_void_p]
        xft.XftColorAllocValue.argtypes = [
            DisplayPtr,
            ctypes.c_void_p,
            Colormap,
            ctypes.POINTER(XRenderColor),
            ctypes.POINTER(XftColor),
        ]
        xft.XftColorAllocValue.restype = ctypes.c_int
        xft.XftDrawStringUtf8.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(XftColor),
            ctypes.POINTER(XftFontHeader),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
        ]
        xft.XftTextExtentsUtf8.argtypes = [
            DisplayPtr,
            ctypes.POINTER(XftFontHeader),
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.POINTER(XGlyphInfo),
        ]
    except AttributeError:  # pragma: no cover - unexpected libXft build
        print(None)
        return None
    print(xft)
    return xft


def _load_xext() -> Any:
    """Return libXext with the shape calls the window-id glyph needs.

    Parameters: none.

    Returns: the configured library, or None when shape support is missing.
    """
    print("parameters=none")
    name = ctypes.util.find_library("Xext")
    if not name:
        print(None)
        return None
    try:
        xext = ctypes.CDLL(name)
    except OSError:
        print(None)
        return None
    try:
        xext.XShapeCombineMask.argtypes = [
            DisplayPtr,
            Window,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            Window,
            ctypes.c_int,
        ]
        xext.XShapeQueryExtents.argtypes = [
            DisplayPtr,
            Window,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
        ]
        xext.XShapeQueryExtents.restype = ctypes.c_int
    except AttributeError:
        print(None)
        return None
    print(xext)
    return xext


_XFT = _load_xft()
_XEXT = _load_xext()
_XINERAMA = _load_xinerama()
# The heads move only when the operator replugs or rearranges a monitor, so the
# layout is cached between reads instead of costing a round trip per poll.
MONITOR_LAYOUT_TTL_SECONDS = 2.0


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
    completion_id: str = ""


@dataclass(frozen=True)
class BannerSpec:
    """Identity/status text shown at the top-left corner of one terminal.

    The driver sends the static prefix and the absolute reset moment once; the
    helper re-renders the remaining time locally so the countdown ticks in real
    time instead of only on monitor ticks.

    Attributes:
        prefix: Static text before the countdown (``reset``).
        deadline: Reset moment in epoch seconds.
        rgb: Text color (taskbar-bar gradient for the remaining budget).
        preferred: Whether to paint the CX account's priority underline.
        fallback: Default CX destination when the console has no explicit target.
    """

    prefix: str
    deadline: int
    rgb: tuple[int, int, int]
    preferred: bool = False
    fallback: str = ""

    def text(self, now: float | None = None) -> str:
        """Render the banner and its live countdown.

        Parameters: self - banner spec; now - optional current epoch.
        Returns: the banner text.
        """
        print(f"self={self} now={now}")
        result = timer_text(self.display_prefix, self.deadline, now)
        print(result)
        return result

    @cached_property
    def display_prefix(self) -> str:
        """Show the automatic destination when there is no explicit target.

        Parameters: self - banner spec carrying its saved and automatic destinations.
        Returns: the identity and status prefix used for rendering.
        """
        print(f"self={self}")
        result = self.prefix
        account = parse_cli_banner(self.prefix) if self.fallback else None
        if account is not None and not account[1]:
            identity, _, forever, status = account
            result = cli_banner_identity(identity, self.fallback, forever) + status
        print(result)
        return result

    @cached_property
    def background_rgb(self) -> tuple[int, int, int]:
        """Select the background for the account target shown on this badge.

        Parameters: self - banner spec with its published or locally updated label.
        Returns: a destination color for cross-provider transfer, teal for native
            CX retargeting, or charcoal when no transfer is set.
        """
        print(f"self={self}")
        account = parse_cli_banner(self.display_prefix)
        background = BANNER_BG_RGB
        if account is not None:
            instance, target, _, _ = account
            if isinstance(target, str) and target != instance:
                background = CLI_FAILOVER_BG_RGB.get(target[:2], BANNER_BG_RGB)
            elif isinstance(target, int) and target and f"CX{target}" != instance:
                background = CODEX_FAILOVER_BG_RGB
        print(background)
        return background

    @cached_property
    def cycle_forever(self) -> bool:
        """Whether this badge marks forever-cycling failover.

        Parameters: self - banner spec with its published or locally updated label.
        Returns: True when the prefix carries the trailing ∞ forever marker.
        """
        print(f"self={self}")
        account = parse_cli_banner(self.prefix)
        result = bool(account is not None and account[2])
        print(result)
        return result


class ReviewBadgeSpec(BannerSpec):
    """Render the red titlebar control for opening outgoing commit review."""

    background_rgb = REVIEW_BACKGROUND_RGB


def parse_cli_banner(prefix: str) -> tuple[str, int | str, bool, str] | None:
    """Parse a console badge and its optional failover arrow and mode.

    Parameters: prefix - banner text including any trailing quota status.
    Returns: source badge, target tag or Codex number, repeat flag and status,
        or None when there is no account identity.
    """
    print(f"prefix={prefix}")
    match = re.fullmatch(
        r"([A-Z]{2}[1-9][0-9]*)(?:→([A-Z]{2})?([1-9][0-9]*))?(∞)?( · .*)?",
        prefix,
    )
    result = None
    if match:
        identity, family, number, marker, status = match.groups()
        if not number or family or identity.startswith("CX"):
            target = f"{family}{number}" if family else int(number or 0)
            result = (identity, target, bool(marker), status or "")
    print(result)
    return result


@dataclass(frozen=True)
class AgeSpec:
    """Activity age or live run timer shown at the top-right of one terminal.

    The driver sends only the absolute instant; the helper re-renders the text
    locally so the label ticks in place between tracker ticks.

    Attributes:
        since: The instant the label counts from, in epoch seconds — the run's
            start while ``running``, else the last file change.
        rgb: Text color (the notes app's metadata grey, or RUNNING yellow).
        running: True renders the ``12:34`` run timer instead of ``5m ago``.
        behind: Optional main checkout lag count, displayed left of the time.
        unpushed: Optional local-only commit count, displayed before the lag count.
        estimate_label: ACC local remaining-work forecast shown beside timed tasks.
        waiting_reset: True renders a negative countdown to ``since``.
        paused: True treats ``since`` as a fixed elapsed duration.
    """

    since: int
    rgb: tuple[int, int, int] = ACTIVITY_AGE_RGB
    running: bool = False
    waiting_reset: bool = False
    behind: int | None = None
    estimate_label: str = ""
    unpushed: int | None = None
    paused: bool = False

    def text(self, now: float | None = None) -> str:
        """Render a timer or age with a numeric forecast and no diagnostic chatter.

        Parameters: self - received timer metadata; now - display time or None for the current clock.
        Returns: the rendered timer/age with optional Git counts and numeric forecast.
        """
        print(f"self={object.__repr__(self)} now={now}")
        if self.paused:
            token = format_run_timer(self.since)
        elif self.waiting_reset:
            moment = time.time() if now is None else float(now)
            token = f"-{format_run_timer(max(self.since - moment, 0))}"
        elif self.running:
            token = run_timer_text(self.since, now)
        else:
            token = activity_age_text(self.since, now)
        estimate = task_estimate_label({'task_time_estimate': {'status': 'estimated', 'label': self.estimate_label}})
        if token and estimate and (self.running or self.waiting_reset):
            token = f"{token} · {estimate}"
        result = format_age_with_commit_counts(token, self.unpushed, self.behind)
        print(result)
        return result


@dataclass(frozen=True)
class IndexSpec:
    """The workspace number shown in its own box at the top-left corner.

    The number is recomputed from live geometry on the helper's own poll (see
    :meth:`OutlineHelperApp._apply_indexes`), so it follows retiling and moves
    between workspaces without the tracker pushing anything.

    Attributes:
        number: 1-based row-major position of this terminal on its workspace.
        rgb: Text color.
    """

    number: int
    rgb: tuple[int, int, int] = INDEX_BADGE_RGB

    def text(self, now: float | None = None) -> str:
        """Return the badge text; static, so ``now`` is ignored."""
        del now
        return str(self.number) if self.number > 0 else ""


@dataclass(frozen=True)
class TagsSpec:
    """Catalog display names shown in their own box left of the age label.

    The tracker sends the joined names once; the helper paints them as a
    static string. An empty name list hides the box so it occupies no width.

    Attributes:
        names: Display names in the note's assignment order.
        rgb: Text color on the shared dark banner fill.
    """

    names: tuple[str, ...] = ()
    rgb: tuple[int, int, int] = INDEX_BADGE_RGB

    def text(self, now: float | None = None) -> str:
        """Return the joined tag label; static, so ``now`` is ignored."""
        del now
        return " · ".join(str(name).strip() for name in self.names if str(name).strip())


@dataclass(frozen=True)
class WorkflowProgressSpec:
    """A slim colored phase bar, anchored below the top-right titlebar."""

    tasks: tuple[WorkflowTask, ...]
    microsteps: tuple[WorkflowMicrostep, ...] = ()
    estimate_label: str = ""
    rgb: tuple[int, int, int] = (0xE8, 0xEC, 0xF4)
    awaiting_plan: bool = False
    awaiting_update: bool = False
    code_summaries: tuple[dict, ...] = ()
    ended: str = ""
    unreported: tuple[str, ...] = ()
    skip_reason: str = ""
    feature_estimates: dict | None = None
    loaded_skills: tuple[str, ...] = ()
    interaction_mode: str = ''
    interaction_state: str = ''
    task_pending: bool = False
    checkpoint_due: bool = False

    @property
    def progress(self) -> WorkflowProgress:
        """Build the measured workflow state used by both panel views.

        Parameters: self - workflow panel specification.
        Returns: measured phases, steps, and interaction state.
        """
        print(f"self={object.__repr__(self)}")
        result = WorkflowProgress(
            self.tasks, self.microsteps, ended=self.ended,
            unreported=self.unreported, skip_reason=self.skip_reason,
            interaction_mode=self.interaction_mode, interaction_state=self.interaction_state,
            task_pending=self.task_pending,
            checkpoint_due=self.checkpoint_due,
        )
        print(result)
        return result

    def text(self, now: float | None = None, *, details: bool = True) -> str:
        """Show measured progress with grouped feature descriptions or startup state.

        Parameters: self - progress specification; now - optional display time;
            details - whether to include task descriptions, skips, and observed skills.
        Returns: the live headline alone or the expanded workflow text.
        """
        print(f"self={object.__repr__(self)} now={now} details={details}")
        if self.awaiting_plan and self.interaction_mode == 'question':
            result = 'Question answered' if self.interaction_state == 'complete' else 'Question'
        elif self.awaiting_plan:
            result = AWAITING_WORKFLOW_LABEL if self.awaiting_update else "Awaiting plan"
        else:
            progress = self.progress
            label = progress.label
            estimate_label = task_estimate_label({'task_time_estimate': {'status': 'estimated', 'label': self.estimate_label}})
            caption = f"{label} · {estimate_label}" if label and estimate_label else label
            result = caption
            if details:
                descriptions = workflow_description_lines(progress, self.code_summaries, self.feature_estimates)
                if label == 'Complete' and descriptions:
                    caption = ''
                skip_lines = [wrapped for line in progress.skipped_text.splitlines()
                              for wrapped in textwrap.wrap(line, width=64)]
                result = "\n".join([caption, *skip_lines, *descriptions]).strip('\n')
        if details and self.loaded_skills:
            result += '\n\n' + '\n'.join(textwrap.wrap(', '.join(self.loaded_skills), width=64))
        print(result)
        return result

    def rectangles(self, width: int, now: float | None = None) -> tuple[tuple[int, int, tuple[int, int, int]], ...]:
        """Lay out measured segments or one neutral startup strip.

        Parameters: self - progress specification; width - available bar pixels;
            now - animation time in seconds, or None for full-intensity colors.
        Returns: disjoint offsets, widths and colors within the bar.
        """
        print(f"self={object.__repr__(self)} width={width} now={now}")
        if self.awaiting_plan:
            color = (92, 168, 255) if self.interaction_mode == 'question' else workflow_indicator_rgb(now) if self.awaiting_update else (48, 52, 64)
            result = ((0, width, color),) if width > 0 else ()
            print(result)
            return result
        palette = ((92, 168, 255), (174, 129, 255), (55, 211, 190), (238, 171, 87))
        if any(phase == INVESTIGATE_PHASE for phase, _ in self.tasks):
            palette = ((151, 196, 111), *palette)
        active_rgb = (92, 168, 255) if self.interaction_mode == 'question' else workflow_indicator_rgb(now)
        segments = []
        for index, (phase, phase_status) in enumerate(self.tasks):
            steps = [s for s in self.microsteps if s.phase == phase and s.status != "skipped"]
            actions = ([(s.status, s.feature) for s in steps]
                       if steps and (phase_status != "skipped" or phase in self.unreported)
                       else [(phase_status, "")])
            for status, feature in actions:
                color = palette[index % len(palette)] if status == "complete" else (
                    active_rgb if status == "in_progress" else (
                        (72, 77, 89) if status == "skipped" else (48, 52, 64)))
                segments.append((phase, feature, color))
        count = len(segments)
        if not count or width <= 0:
            print(())
            return ()
        gaps = [7 if segments[i][0] != segments[i + 1][0] else
                5 if segments[i][1] != segments[i + 1][1] else 2 for i in range(count - 1)]
        # Collapse gaps before blocks become too narrow; every pixel remains
        # bounded even when a large plan is shown in a small terminal.
        if width < count * 3 + sum(gaps):
            gaps = [min(1, gap) for gap in gaps]
        if width < count + sum(gaps):
            gaps = [0 for gap in gaps]
        usable = width - sum(gaps)
        rects = []
        inset = 0
        for index, (_, _, color) in enumerate(segments):
            left = usable * index // count + inset
            right = usable * (index + 1) // count + inset
            if right > left:
                rects.append((left, right - left, color))
            if index < len(gaps):
                inset += gaps[index]
        result = tuple(rects)
        print(result)
        return result


def workflow_description_lines(progress: WorkflowProgress, code_summaries: tuple[dict, ...],
                               feature_estimates: dict | None = None) -> list[str]:
    """Show the active feature, next actions and a compact completion history.

    Parameters: progress - measured phases and cycle rows; code_summaries - cached code descriptions;
        feature_estimates - current-feature local forecasts, or None.
    Returns: active feature text and bounded Todo/Completed previews with omitted counts.
    """
    print(f'progress={progress} code_summaries={code_summaries} feature_estimates={feature_estimates}')
    rows = [row for row in code_summaries if row.get('summary') and row.get('status') != 'skipped']
    docs = [(index, step) for index, step in enumerate(progress.microsteps, start=1)
            if step.phase == 'Write documentation']
    if len(docs) < 2 or dict(progress.tasks).get('Write documentation') == 'skipped':
        docs = []
    cycles = [s for s in progress.microsteps if s.phase == 'Write code' and s.stage in STAGE_LABELS]
    current = workflow_current_code_step(cycles) if progress.stage == 'Write code' else None
    numbers = workflow_feature_numbers(cycles, workflow_phase_order(progress.tasks))
    code_order = {f'{numbers[step.feature]}.2': index
                  for index, step in enumerate(progress.microsteps, start=1)
                  if step.phase == 'Write code' and step.stage == '3.2'}
    current_number = f'{numbers[current.feature]}.2' if current is not None else ''
    forecast = feature_estimates.get(current.feature) if isinstance(feature_estimates, dict) and current else None
    forecast_label = task_estimate_label({'task_time_estimate': forecast})
    suffix = f' · {forecast_label}' if forecast_label else ''
    active, todo, completed = [], [], []
    for row in rows:
        line = f"{row['number'].partition('.')[0]} · {row['summary']}"
        if row.get('status') == 'complete':
            completed.append((code_order.get(row['number'], 0), line))
        elif row['number'] == current_number:
            active.append(f"{numbers[current.feature]} · {row['summary']}{suffix}")
        else:
            todo.append(line)
    for index, step in docs:
        if step.status == 'complete':
            completed.append((index, step.action))
        elif step.status == 'pending':
            todo.append(step.action)
    result = [*active]
    if todo:
        result.extend(['', 'Todo:', *todo[:WORKFLOW_LIST_PREVIEW_LIMIT]])
        remaining = len(todo) - WORKFLOW_LIST_PREVIEW_LIMIT
        if remaining > 0:
            result.append(f'… {remaining} more pending')
    if completed:
        history = [line for _, line in reversed(sorted(completed, key=lambda entry: entry[0]))]
        counts = Counter(history)
        latest = list(dict.fromkeys(history))[:WORKFLOW_LIST_PREVIEW_LIMIT]
        result.extend(['', 'Completed:'])
        for line in reversed(latest):
            count = counts[line]
            result.append(f'{line} ×{count}' if count > 1 else line)
        earlier = len(completed) - sum(counts[line] for line in latest)
        if earlier:
            result.append(f'… {earlier} earlier completions')
    print(result)
    return result


def workflow_indicator_rgb(now: float | None) -> tuple[int, int, int]:
    """Blend active yellow from full opacity to 30% and back in three seconds.

    Parameters: now - animation time in seconds, or None for full opacity.
    Returns: yellow blended against the workflow panel's background.
    """
    print(f"now={now}")
    from math import cos, tau

    alpha = 1.0 if now is None else 0.3 + 0.7 * (1 + cos(tau * (now % 3.0) / 3.0)) / 2
    # X11 child-window opacity is ignored by Mutter. Blend the segment's
    # pixels directly so the caption and completed blocks remain steady.
    result = tuple(round(bg + (fg - bg) * alpha)
                   for bg, fg in zip(BANNER_BG_RGB, (255, 198, 79)))
    print(result)
    return result


class X11Display:
    """Thin owner for the X connection + color cache."""

    def __init__(self) -> None:
        """Open the X11 display and initialize its caches.

        Parameters: self - the display wrapper being initialized.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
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
        self.atom_hidden = _X11.XInternAtom(self.dpy, b"_NET_WM_STATE_HIDDEN", False)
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
        self.visual = _X11.XDefaultVisual(self.dpy, self.screen)
        self._xft_font: Any = None
        self._xft_font_tried = False
        self._xft_colors: dict[tuple[int, int, int], XftColor] = {}
        self._monitors: tuple[MonitorRect, ...] = ()
        self._monitors_read_at: float | None = None
        print(None)

    def monitor_layout(self) -> tuple[MonitorRect, ...]:
        """Return the desktop's heads, re-reading them at most every few seconds.

        Returns:
            The layout in Xinerama order, or an empty tuple when Xinerama is
            unavailable or answered with nothing — the numbering then treats
            the desktop as one sheet, exactly as it did before the layout was
            consulted.
        """
        now = time.monotonic()
        cached_at = self._monitors_read_at
        if cached_at is not None and now - cached_at < MONITOR_LAYOUT_TTL_SECONDS:
            return self._monitors
        self._monitors_read_at = now
        layout = self._read_monitor_layout()
        if layout != self._monitors:
            LOGGER.info("monitor layout: %s", layout)
            self._monitors = layout
        return self._monitors

    def _read_monitor_layout(self) -> tuple[MonitorRect, ...]:
        """Ask Xinerama for the current heads.

        Returns:
            One :class:`MonitorRect` per head, or an empty tuple when the
            extension is missing or the query failed.
        """
        if _XINERAMA is None:
            return ()
        count = ctypes.c_int(0)
        screens = _XINERAMA.XineramaQueryScreens(self.dpy, ctypes.byref(count))
        if not screens:
            return ()
        try:
            return tuple(
                MonitorRect(
                    x=int(screens[index].x_org),
                    y=int(screens[index].y_org),
                    width=int(screens[index].width),
                    height=int(screens[index].height),
                )
                for index in range(max(count.value, 0))
            )
        finally:
            _X11.XFree(screens)

    def xft_font(self) -> Any:
        """Return the shared banner font, opening it on first use.

        Returns:
            ``XftFont`` pointer, or None when libXft is missing or no
            candidate font resolves (the banner is then skipped entirely).
        """
        if self._xft_font_tried:
            return self._xft_font
        self._xft_font_tried = True
        if _XFT is None:
            LOGGER.warning("libXft unavailable; rate-limit banner disabled")
            return None
        for name in BANNER_FONT_CANDIDATES:
            font = _XFT.XftFontOpenName(self.dpy, self.screen, name.encode())
            if font:
                self._xft_font = font
                LOGGER.info("banner font opened name=%s", name)
                return font
        LOGGER.warning("no banner font matched; rate-limit banner disabled")
        return None

    def xft_color(self, rgb: tuple[int, int, int]) -> Any:
        """Return (and cache) an allocated Xft color for an RGB triple.

        Args:
            rgb: 8-bit color triple.

        Returns:
            ``XftColor`` instance, or None when allocation failed.
        """
        key = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        cached = self._xft_colors.get(key)
        if cached is not None:
            return cached
        if _XFT is None:
            return None
        render = XRenderColor(
            red=key[0] * 257, green=key[1] * 257, blue=key[2] * 257, alpha=0xFFFF
        )
        color = XftColor()
        ok = _XFT.XftColorAllocValue(
            self.dpy,
            self.visual,
            self.cmap,
            ctypes.byref(render),
            ctypes.byref(color),
        )
        if not ok:
            return None
        self._xft_colors[key] = color
        return color

    def text_extents(self, text: str) -> tuple[int, int, int] | None:
        """Measure banner text.

        Args:
            text: UTF-8 text to measure.

        Returns:
            ``(advance_width, line_height, ascent)`` in pixels, or None when
            no font is available.
        """
        font = self.xft_font()
        if font is None or _XFT is None:
            return None
        encoded = text.encode("utf-8")
        info = XGlyphInfo()
        _XFT.XftTextExtentsUtf8(
            self.dpy, font, encoded, len(encoded), ctypes.byref(info)
        )
        metrics = font.contents
        return (
            int(info.xOff) or int(info.width),
            int(metrics.height),
            int(metrics.ascent),
        )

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

    def window_is_hidden(self, win: int) -> bool:
        """Read the window manager's EWMH hidden state on the existing connection.

        Parameters: self - open X11 display; win - terminal's client window ID.
        Returns: True when the window manager marks the terminal hidden.
        """
        print(f"self={object.__repr__(self)} win={win}")
        property_type = Atom()
        property_format = ctypes.c_int()
        count = ctypes.c_ulong()
        remaining = ctypes.c_ulong()
        value = ctypes.c_void_p()
        # Request the full atom list, measured in 32-bit units by Xlib.
        status = _X11.XGetWindowProperty(
            self.dpy, win, self.atom_net_wm_state, 0, 0x1FFFFFFF, False, self.atom_atom,
            ctypes.byref(property_type), ctypes.byref(property_format),
            ctypes.byref(count), ctypes.byref(remaining), ctypes.byref(value),
        )
        try:
            hidden = False
            if (
                status == 0 and value
                and property_type.value == self.atom_atom and property_format.value == 32
            ):
                atoms = ctypes.cast(value, ctypes.POINTER(Atom))
                hidden = self.atom_hidden in atoms[:count.value]
        finally:
            if value:
                _X11.XFree(value)
        print(hidden)
        return hidden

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

    def focused_toplevel(self) -> int | None:
        """Return the WM frame for the keyboard-focused X11 window.

        Pointer-root focus, the root window, and failed lookups have no
        comparable application frame; callers should preserve their outlines
        when focus cannot be resolved.
        """
        focused = Window(0)
        revert_to = ctypes.c_int(0)
        if not _X11.XGetInputFocus(
            self.dpy, ctypes.byref(focused), ctypes.byref(revert_to)
        ):
            return None
        focused_id = int(focused.value)
        if focused_id in (0, 1, int(self.root)):
            return None
        return self.toplevel_ancestor(focused_id)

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
        *,
        background_pixmap: int = 0,
    ) -> None:
        """Move/resize one strip and refresh color/parenting.

        Parameters: self - open X11 display; win - strip window id; x - left
            edge; y - top edge; w - width in pixels; h - height in pixels;
            rgb - background color; opacity - strip opacity (0.2–1.0);
            parent - terminal frame for parent-relative coordinates, or None
            for root coordinates; background_pixmap - painted background to
            install and release, or 0 for a solid strip.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} win={win} x={x} y={y} w={w} h={h} "
              f"rgb={rgb} opacity={opacity} parent={parent} background_pixmap={background_pixmap}")
        if background_pixmap:
            target_parent = self.root if parent is None else parent
            if self.parent_of(win) != target_parent:
                self.reparent(win, target_parent, x, y)
            _X11.XSetWindowBackgroundPixmap(self.dpy, win, background_pixmap)
            _X11.XFreePixmap(self.dpy, background_pixmap)
        else:
            _X11.XSetWindowBackground(self.dpy, win, self.pixel_for(rgb))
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
        print(None)

    def create_banner_pixmap(self, win: int, width: int, height: int) -> int:
        """Prepare a panel-sized background before touching the visible window.

        Parameters: self - open X11 display; win - panel window; width - width
            in pixels; height - height in pixels.
        Returns: background pixmap owned by the caller, or 0 on allocation failure.
        """
        print(f"self={object.__repr__(self)} win={win} width={width} height={height}")
        depth = _X11.XDefaultDepth(self.dpy, self.screen)
        pixmap = _X11.XCreatePixmap(self.dpy, win, width, height, depth)
        if pixmap:
            self.paint_progress(pixmap, ((0, 0, width, height, BANNER_BG_RGB),))
        print(pixmap)
        return pixmap

    def set_banner_drawable(self, draw: Any, drawable: int) -> None:
        """Direct the existing Xft context to a window or its backing pixmap.

        Parameters: self - open X11 display; draw - banner Xft context;
            drawable - destination X11 window or pixmap id.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} draw={draw} drawable={drawable}")
        if draw:
            _XFT.XftDrawChange(draw, drawable)
        print(None)

    def repaint_strip(self, win: int, rgb: tuple[int, int, int], opacity: float) -> None:
        """Update border pixels without remapping, moving, or raising the strip."""
        _X11.XSetWindowBackground(self.dpy, win, self.pixel_for(rgb))
        _X11.XClearWindow(self.dpy, win)
        self._set_opacity(win, opacity)

    def paint_progress(
        self, win: int,
        rectangles: tuple[tuple[int, int, int, int, tuple[int, int, int]], ...],
    ) -> None:
        """Paint solid colored segments with the display's reusable graphics context."""
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        for x, y, width, height, rgb in rectangles:
            _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
            _X11.XFillRectangle(self.dpy, win, gc, x, y, width, height)
        _X11.XFlush(self.dpy)

    def paint_rect_outline(
        self, win: int, width: int, height: int,
        rgb: tuple[int, int, int], thickness: int = 2,
    ) -> None:
        """Draw a hollow rectangular outline along a window's inner edges.

        Parameters: self - open X11 display; win - target window; width -
            window width in pixels; height - window height in pixels; rgb -
            outline color; thickness - stroke width in pixels.
        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} win={win} width={width} "
            f"height={height} rgb={rgb} thickness={thickness}"
        )
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        w = max(1, int(width))
        h = max(1, int(height))
        t = max(1, int(thickness))
        _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
        for x, y, rw, rh in (
            (0, 0, w, t),
            (0, h - t, w, t),
            (0, 0, t, h),
            (w - t, 0, t, h),
        ):
            _X11.XFillRectangle(self.dpy, win, gc, x, y, rw, rh)
        _X11.XFlush(self.dpy)
        print(None)

    def paint_ready_glow(
        self, win: int, edge: str, width: int, height: int,
        base: tuple[int, int, int], intensity: float,
    ) -> None:
        """Replace the phase border with a white core and neutral inward falloff.

        Draw directly into the existing child strip, without moving, mapping,
        or raising it. Child-window opacity is ignored by the compositor, so
        every gradient pixel carries its own white alpha blend instead.
        """
        gc = getattr(self, "_glow_gc", None)
        if gc is None:
            gc = self._glow_gc = _X11.XCreateGC(self.dpy, self.root, 0, None)
        horizontal = edge in ("top", "bottom")
        thickness = height if horizontal else width
        for depth, rgb in enumerate(ready_glow_profile(base, intensity, thickness)):
            position = thickness - 1 - depth if edge in ("bottom", "right") else depth
            _X11.XSetForeground(self.dpy, gc, self.pixel_for(rgb))
            _X11.XFillRectangle(
                self.dpy, win, gc,
                0 if horizontal else position, position if horizontal else 0,
                width if horizontal else 1, 1 if horizontal else height,
            )

    def create_glyph_window(self) -> int:
        """Create an unmapped glyph window that can join a 32-bit frame.

        Parameters: self - the X11 display.

        Returns: the new window id.
        """
        print(f"self={object.__repr__(self)}")
        win = _X11.XCreateSimpleWindow(
            self.dpy,
            self.root,
            0,
            0,
            1,
            1,
            0,
            0,
            0,
        )
        attrs = XSetWindowAttributes()
        attrs.override_redirect = 1
        _X11.XChangeWindowAttributes(
            self.dpy, win, CWOverrideRedirect, ctypes.byref(attrs)
        )
        _X11.XStoreName(self.dpy, win, b"phrase-outline-window-id")
        self._set_skip_hints(win)
        # A plain pixel, never ParentRelative: that pixmap makes reparent
        # into the frame fail, and the digits stay on the root.
        _X11.XSetWindowBackground(self.dpy, win, 0)
        _X11.XFlush(self.dpy)
        result = int(win)
        print(result)
        return result

    def place_glyph(
        self,
        win: int,
        x: int,
        y: int,
        w: int,
        h: int,
        parent: int | None = None,
    ) -> None:
        """Reparent one glyph window and leave it unmapped until the digits exist.

        Parameters: self - the X11 display; win - glyph window id; x - left
            edge; y - top edge; w - width in pixels; h - height in pixels;
            parent - frame window to adopt, or None.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} win={win} x={x} y={y} "
            f"w={w} h={h} parent={parent}"
        )
        if window_id_uses_parent_relative():
            _X11.XSetWindowBackgroundPixmap(self.dpy, win, PARENT_RELATIVE_PIXMAP)
        else:
            _X11.XSetWindowBackground(self.dpy, win, 0)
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
        self._set_skip_hints(win)
        _X11.XFlush(self.dpy)
        print(None)

    def _draw_glyph_pixmap(
        self, win: int, text: str, ascent: int, width: int, height: int,
    ) -> int:
        """Draw white digits on a black pixmap the size of the glyph window.

        Parameters: self - the X11 display; win - glyph window used as the
            pixmap drawable; text - the display id digits; ascent - font
            baseline; width - pixmap width; height - pixmap height.

        Returns: the pixmap id, or 0 when the digits cannot be drawn.
        """
        print(
            f"self={object.__repr__(self)} win={win} text={text} "
            f"ascent={ascent} width={width} height={height}"
        )
        font = self.xft_font()
        color = self.xft_color((255, 255, 255))
        if _XFT is None or font is None or color is None or not text:
            print(0)
            return 0
        depth = int(_X11.XDefaultDepth(self.dpy, self.screen))
        pixmap = int(_X11.XCreatePixmap(
            self.dpy, Window(int(win)), int(width), int(height), depth,
        ))
        if not pixmap:
            print(0)
            return 0
        gc = _X11.XCreateGC(self.dpy, Window(pixmap), 0, None)
        _X11.XSetForeground(self.dpy, gc, 0)
        _X11.XFillRectangle(
            self.dpy, Window(pixmap), gc, 0, 0, int(width), int(height),
        )
        _X11.XFreeGC(self.dpy, gc)
        draw = _XFT.XftDrawCreate(
            self.dpy, Window(pixmap), self.visual, self.cmap,
        )
        if not draw:
            _X11.XFreePixmap(self.dpy, Window(pixmap))
            print(0)
            return 0
        encoded = str(text).encode("utf-8")
        _XFT.XftDrawStringUtf8(
            draw, ctypes.byref(color), font, 0, int(ascent), encoded, len(encoded),
        )
        _XFT.XftDrawDestroy(draw)
        print(pixmap)
        return pixmap

    def _ink_bitmap_from_pixmap(self, pixmap: int, width: int, height: int) -> bytes:
        """Read a glyph pixmap and pack only its bright digit pixels.

        Parameters: self - the X11 display; pixmap - drawn digit pixmap;
            width - pixmap width; height - pixmap height.

        Returns: the LSB ink bitmap, or empty bytes when the image is unreadable.
        """
        print(
            f"self={object.__repr__(self)} pixmap={pixmap} "
            f"width={width} height={height}"
        )
        image = _X11.XGetImage(
            self.dpy,
            Window(int(pixmap)),
            0,
            0,
            int(width),
            int(height),
            ALL_PLANES,
            Z_PIXMAP,
        )
        if not image:
            print(b"")
            return b""
        bright = []
        for y in range(int(height)):
            for x in range(int(width)):
                bright.append(pixel_is_glyph_ink(int(_X11.XGetPixel(image, x, y))))
        _X11.XDestroyImage(image)
        bitmap = glyph_ink_bitmap(width, height, bright)
        print(bitmap)
        return bitmap

    def _clip_glyph_window(
        self, win: int, bitmap: bytes, width: int, height: int,
    ) -> bool:
        """Clip one glyph window to the bright pixels in an ink bitmap.

        Parameters: self - the X11 display; win - glyph window; bitmap -
            LSB-first ink mask; width - mask width; height - mask height.

        Returns: True when the window's bounding region is shaped.
        """
        print(
            f"self={object.__repr__(self)} win={win} bitmap={bitmap} "
            f"width={width} height={height}"
        )
        if _XEXT is None or not bitmap or not any(bitmap):
            print(False)
            return False
        raw = (ctypes.c_char * len(bitmap)).from_buffer_copy(bitmap)
        mask = int(_X11.XCreateBitmapFromData(
            self.dpy,
            Window(int(win)),
            ctypes.cast(raw, ctypes.c_void_p),
            int(width),
            int(height),
        ))
        if not mask:
            print(False)
            return False
        _XEXT.XShapeCombineMask(
            self.dpy, Window(int(win)), SHAPE_BOUNDING, 0, 0, Window(mask), SHAPE_SET,
        )
        _X11.XFreePixmap(self.dpy, Window(mask))
        shaped = ctypes.c_int(0)
        box_x = ctypes.c_int(0)
        box_y = ctypes.c_int(0)
        box_w = ctypes.c_uint(0)
        box_h = ctypes.c_uint(0)
        clip_shaped = ctypes.c_int(0)
        clip_x = ctypes.c_int(0)
        clip_y = ctypes.c_int(0)
        clip_w = ctypes.c_uint(0)
        clip_h = ctypes.c_uint(0)
        queried = _XEXT.XShapeQueryExtents(
            self.dpy,
            Window(int(win)),
            ctypes.byref(shaped),
            ctypes.byref(box_x),
            ctypes.byref(box_y),
            ctypes.byref(box_w),
            ctypes.byref(box_h),
            ctypes.byref(clip_shaped),
            ctypes.byref(clip_x),
            ctypes.byref(clip_y),
            ctypes.byref(clip_w),
            ctypes.byref(clip_h),
        )
        result = bool(queried) and bool(shaped.value)
        print(result)
        return result

    def show_ink_glyph(
        self,
        win: int,
        text: str,
        ascent: int,
        width: int,
        height: int,
        previous_pixmap: int,
    ) -> int:
        """Shape a glyph to its white digits and map it only after that clip.

        Parameters: self - the X11 display; win - glyph window; text - digits
            to draw; ascent - font baseline; width - glyph width; height -
            glyph height; previous_pixmap - pixmap to release after the new
            one is installed, or 0.

        Returns: the live text pixmap id, or 0 when the glyph stays unmapped.
        """
        print(
            f"self={object.__repr__(self)} win={win} text={text} "
            f"ascent={ascent} width={width} height={height} "
            f"previous_pixmap={previous_pixmap}"
        )
        pixmap = self._draw_glyph_pixmap(win, text, ascent, width, height)
        if not pixmap:
            print(0)
            return 0
        bitmap = self._ink_bitmap_from_pixmap(pixmap, width, height)
        if not self._clip_glyph_window(win, bitmap, width, height):
            _X11.XFreePixmap(self.dpy, Window(pixmap))
            print(0)
            return 0
        _X11.XSetWindowBackgroundPixmap(self.dpy, Window(int(win)), pixmap)
        _X11.XClearWindow(self.dpy, Window(int(win)))
        _X11.XMapWindow(self.dpy, Window(int(win)))
        _X11.XRaiseWindow(self.dpy, Window(int(win)))
        if previous_pixmap and int(previous_pixmap) != pixmap:
            _X11.XFreePixmap(self.dpy, Window(int(previous_pixmap)))
        _X11.XFlush(self.dpy)
        print(pixmap)
        return pixmap

    def destroy(self, win: int) -> None:
        """Destroy one strip window and flush the X11 connection."""
        _X11.XDestroyWindow(self.dpy, win)
        _X11.XFlush(self.dpy)

    def close(self) -> None:
        """Close the X11 display connection."""
        gc = getattr(self, "_glow_gc", None)
        if gc is not None:
            _X11.XFreeGC(self.dpy, gc)
        _X11.XCloseDisplay(self.dpy)


def wrap_skill_lines(names: tuple[str, ...], width: int,
                     measure: Callable[[str], tuple[int, int, int] | None]) -> list[str]:
    """Wrap observed skill names inside an existing panel's measured text area.

    Parameters: names - ordered skill names; width - available pixels;
        measure - font extent operation returning width, height and ascent.
    Returns: comma-separated lines that fit, splitting oversized individual names when needed.
    """
    print(f'names={names} width={width} measure={measure}')
    remaining = ', '.join(names)
    result = []
    while remaining:
        low, high, fitted = 1, len(remaining), 0
        while low <= high:
            middle = (low + high) // 2
            extent = measure(remaining[:middle])
            if extent is not None and extent[0] <= width:
                fitted, low = middle, middle + 1
            else:
                high = middle - 1
        end = max(1, fitted)
        if end < len(remaining):
            boundary = remaining.rfind(' ', 0, end + 1)
            if boundary > 0:
                end = boundary
        result.append(remaining[:end].rstrip())
        remaining = remaining[end:].lstrip()
    print(result)
    return result


class TerminalBannerHost:
    """One corner text strip or multiline panel on a terminal frame.

    Owns a single override-redirect window reparented into the terminal frame
    exactly like the outline strips, so it moves, clips, and is occluded with
    the terminal. The string is re-rendered from the spec's absolute instant on
    every placement tick, which is what makes both the rate-limit countdown and
    the ``N ago`` age live without per-second traffic. Workflow panels reread
    their local Markdown source separately and fit their rows in one Xft box.

    Four corners share this one host: the workspace number badge and the
    CX/rate-limit banner (both left-aligned, the banner indented past the
    badge), the right-aligned grey activity age, which reserves the
    window-control cluster's width so it never lands under the
    minimize/maximize/close buttons, and the tags box immediately left of
    that age label.
    """

    _workflow_click_window = 0
    _workflow_collapsed = False
    _clicked_target: tuple[str, int | str] | None = None
    _clicked_forever: bool = False

    def _set_workflow_clickable(self, enabled: bool) -> None:
        """Bind left-click to the entire workflow window when it has details.

        Parameters: self - banner host; enabled - whether the panel has collapsible details.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} enabled={enabled}")
        if self._workflow_click_window != self.win:
            # Recreating a destroyed window also discards its X11 grabs.
            self._workflow_click_window = 0
        if enabled and not self._workflow_click_window:
            _X11.XGrabButton(
                self.display.dpy, 1, ANY_MODIFIER, self.win, False, BUTTON_PRESS_MASK,
                GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0, 0,
            )
            self._workflow_click_window = self.win
        elif not enabled and self._workflow_click_window:
            _X11.XUngrabButton(self.display.dpy, 1, ANY_MODIFIER, self.win)
            self._workflow_click_window = 0
        if not enabled and self._workflow_collapsed:
            self._workflow_collapsed = False
            self._last_text = ""
        print(None)

    def toggle_workflow_details(self) -> None:
        """Flip detail visibility for the next placement of a visible workflow box.

        Parameters: self - banner host for the clicked X11 window.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self._visible and self.win and self._workflow_click_window == self.win:
            self._workflow_collapsed = not self._workflow_collapsed
        print(None)

    def set_clickable(self, enabled: bool) -> None:
        """Mark this banner window as a click target for the CLI failover cycle.

        Parameters: self - banner host; enabled - whether clicks on the
            banner are grabbed: left-click (plain or Alt) cycles only this
            console's failover target, right-click toggles forever-cycling
            mode.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} enabled={enabled}")
        self.clickable = bool(enabled)
        if not self.clickable:
            self._clicked_target = None
            self._clicked_forever = False
        self._apply_click_grab()
        print(None)

    def _apply_click_grab(self) -> None:
        """Synchronize the passive click grabs with the current window.

        The banner window is recreated whenever X11 drops it, so the grabs
        are re-applied on every placement and released when hidden or
        destroyed. Button 1 (left, plain or Alt) cycles only this console's
        failover target; button 3 (right) toggles forever-cycling failover.

        Parameters: self - banner host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.clickable and self.win and self._click_window != self.win:
            if self._click_window:
                for button in (1, 3):
                    _X11.XUngrabButton(self.display.dpy, button, ANY_MODIFIER, self._click_window)
            for button in (1, 3):
                _X11.XGrabButton(
                    self.display.dpy, button, ANY_MODIFIER, self.win, False,
                    BUTTON_PRESS_MASK, GRAB_MODE_ASYNC, GRAB_MODE_ASYNC, 0, 0,
                )
            self._click_window = self.win
        elif not self.clickable and self._click_window:
            for button in (1, 3):
                _X11.XUngrabButton(self.display.dpy, button, ANY_MODIFIER, self._click_window)
            self._click_window = 0
        print(None)

    def record_click(self) -> bool:
        """Persist one click and prepare the resulting badge for the next paint.

        Parameters: self - banner host whose window received the click.
        Returns: True after persisting and updating the badge, False on a stale
            banner or a registry error.
        """
        print(f"self={object.__repr__(self)}")
        spec = self.spec
        account = parse_cli_banner(spec.prefix) if isinstance(spec, BannerSpec) else None
        if not self.clickable or account is None:
            print(False)
            return False
        from codex_failover import cycle_outline_failover

        instance, _, forever, status = account
        try:
            target = cycle_outline_failover(self.note_id, instance)
        except (OSError, ValueError):
            target = None
        if target is None:
            print(False)
            return False
        self._clicked_target = (instance, target)
        self._clicked_forever = forever
        self.spec = replace(spec, prefix=cli_banner_identity(instance, target, forever) + status)
        print(True)
        return True

    def record_right_click(self) -> bool:
        """Persist one right-click toggling forever-cycling failover.

        Parameters: self - banner host whose window received the right-click.
        Returns: True after persisting and updating the badge, False on a
            stale banner or a registry error.
        """
        print(f"self={object.__repr__(self)}")
        spec = self.spec
        account = parse_cli_banner(spec.prefix) if isinstance(spec, BannerSpec) else None
        if not self.clickable or account is None:
            print(False)
            return False
        from codex_failover import toggle_outline_failover_forever

        instance, _, _, status = account
        try:
            result = toggle_outline_failover_forever(self.note_id, instance)
        except (OSError, ValueError):
            result = None
        if result is None:
            print(False)
            return False
        target, forever = result
        self._clicked_target = (instance, target)
        self._clicked_forever = forever
        self.spec = replace(spec, prefix=cli_banner_identity(instance, target, forever) + status)
        print(True)
        return True

    def __init__(
        self,
        display: X11Display,
        note_id: str,
        *,
        align: str = "left",
        reserve: int = 0,
        indent: int = 0,
        y_offset: int = 0,
    ) -> None:
        """Store the display, note id, and corner; the window opens on first paint.

        Parameters: self - banner host; display - shared X11 display; note_id - outline identity;
            align - left or right edge; reserve - space for window controls;
            indent - space for a preceding badge; y_offset - extra titlebar inset.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} display={display} note_id={note_id} "
              f"align={align} reserve={reserve} indent={indent} y_offset={y_offset}")
        self.display = display
        self.note_id = note_id
        self.align = align
        self.reserve = max(int(reserve), 0)
        self.indent = max(int(indent), 0)
        self.y_offset = max(int(y_offset), 0)
        self.spec: (
            BannerSpec | AgeSpec | IndexSpec | TagsSpec
            | WorkflowProgressSpec | None
        ) = None
        self.win = 0
        self._draw: Any = None
        self._last_text = ""
        self._last_box: tuple[int, int, int, int] | None = None
        self._last_parent: int | None = None
        self._last_rgb: tuple[int, int, int] | None = None
        self._last_draw = 0.0
        self._visible = False
        self._line_height = 0
        # CX-banner click target state: ``clickable`` is the desired state from
        # the tracker; ``_click_window`` is the window currently holding the
        # passive grab (recreated windows re-grab on the next placement).
        self.clickable = False
        self._click_window = 0
        self._clicked_forever = False
        print(None)

    def update_spec(
        self,
        spec: (
            BannerSpec | AgeSpec | IndexSpec | TagsSpec
            | WorkflowProgressSpec | None
        ),
    ) -> None:
        """Apply banner content while awaiting the publisher’s confirmation of a local change.

        Parameters: self - banner host; spec - next content, or None to hide.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} spec={spec}")
        if self._clicked_target is not None:
            instance, target = self._clicked_target
            account = parse_cli_banner(spec.prefix) if isinstance(spec, BannerSpec) else None
            if account is None or account[0] != instance or account[1:3] == (target, self._clicked_forever):
                self._clicked_target = None
                self._clicked_forever = False
            else:
                spec = replace(
                    spec,
                    prefix=cli_banner_identity(instance, target, self._clicked_forever) + account[3],
                )
        if spec == self.spec:
            print(None)
            return
        self.spec = spec
        if not isinstance(spec, WorkflowProgressSpec):
            self._last_text = ""
        if spec is None:
            self.hide()
        print(None)

    def _ensure_window(self) -> bool:
        """Create the banner window and its Xft draw context when needed.

        Returns:
            True when a usable window exists.
        """
        if self.win and self.display.window_exists(self.win):
            return True
        if _XFT is None or self.display.xft_font() is None:
            return False
        self._destroy_draw()
        self.win = self.display.create_strip(BANNER_BG_RGB, BANNER_OPACITY)
        self._draw = _XFT.XftDrawCreate(
            self.display.dpy, Window(self.win), self.display.visual, self.display.cmap
        )
        self._last_box = None
        self._last_parent = None
        self._visible = False
        return bool(self._draw)

    def _destroy_draw(self) -> None:
        """Release the Xft draw context if one exists."""
        if self._draw and _XFT is not None:
            _XFT.XftDrawDestroy(self._draw)
        self._draw = None

    def place(
        self,
        x: int,
        y: int,
        width: int,
        thickness: int,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
        now: float | None = None,
        *,
        max_size: tuple[int, int] | None = None,
    ) -> int:
        """Position the banner and paint the background for its current content.

        Parameters: self - banner host; x - terminal left edge; y - terminal
            top edge; width - terminal width; thickness - outline inset;
            parent - frame window or None; offset - parent geometry or None;
            now - optional epoch-seconds override; max_size - optional workflow
            panel width and height limits in pixels.
        Returns: rendered box width in pixels, or 0 when nothing is shown.
        """
        print(f"self={object.__repr__(self)} x={x} y={y} width={width} "
              f"thickness={thickness} parent={parent} offset={offset} now={now} "
              f"max_size={max_size}")
        if self.spec is None:
            self.hide()
            print(0)
            return 0
        moment = time.time() if now is None else now
        workflow = isinstance(self.spec, WorkflowProgressSpec)
        status_text = replace(self.spec, loaded_skills=()).text(moment) if workflow else self.spec.text(moment)
        if not status_text and not (workflow and self.spec.loaded_skills):
            self.hide()
            print(0)
            return 0
        caption = self.spec.text(moment, details=False) if workflow else status_text
        clickable = workflow and not self.spec.awaiting_plan and bool(caption) and (
            status_text != caption or bool(self.spec.loaded_skills)
        )
        collapsed = clickable and self._workflow_collapsed
        if collapsed:
            status_text = caption
        text = status_text
        lines = status_text.splitlines() or ['']
        extents = [self.display.text_extents(line) for line in lines]
        if not all(extents) or not self._ensure_window():
            self.hide()
            print(0)
            return 0
        if self._workflow_click_window != (self.win if clickable else 0):
            self._set_workflow_clickable(clickable)
        # Re-assert the CX-banner grab: the window may have been recreated
        # since the last placement.
        self._apply_click_grab()
        text_width = max(item[0] for item in extents if item is not None)
        line_height = max(item[1] for item in extents if item is not None)
        ascent = max(item[2] for item in extents if item is not None)
        box_width = min(
            max(1, int(width) - 2 * thickness), text_width + 2 * BANNER_PAD_X
        )
        if workflow:
            panel_padding = WORKFLOW_TEXT_OFFSET + 2 * BANNER_PAD_Y
            available_width = max(1, int(width) - 2 * thickness)
            if max_size is not None:
                max_width, max_height = max_size
                if max_width < 1 or max_height < panel_padding:
                    self.hide()
                    print(0)
                    return 0
                available_width = min(available_width, max_width)
            box_width = min(available_width, max(280, text_width + 2 * BANNER_PAD_X))
            text_area = max(1, box_width - 2 * BANNER_PAD_X)
            lines = [part for line, extent in zip(lines, extents)
                     for part in (wrap_skill_lines((line,), text_area, self.display.text_extents)
                                  if extent and extent[0] > text_area else [line])]
            if self.spec.loaded_skills and not collapsed:
                lines.extend(['', *wrap_skill_lines(self.spec.loaded_skills, text_area,
                                                   self.display.text_extents)])
            if max_size is not None:
                lines = lines[:(max_size[1] - panel_padding) // line_height]
            text = '\n'.join(lines)
            box_height = panel_padding + line_height * len(lines)
        else:
            box_height = line_height * len(lines) + 2 * BANNER_PAD_Y
        # Tucked just inside the outline; the right-aligned age additionally
        # stops short of the window controls (see ``banner_box_x``).
        box_x = banner_box_x(
            x,
            width,
            box_width,
            thickness,
            align=self.align,
            reserve=self.reserve,
            indent=self.indent,
        )
        box_y = int(y) + thickness + self.y_offset
        box = (box_x, box_y, box_width, box_height)
        progress_rects = (self.spec.rectangles(max(1, box_width - 2 * BANNER_PAD_X), now=moment)
                          if workflow else ())
        last_rects = getattr(self, "_last_progress_rects", ())
        same_bar_layout = progress_rects == last_rects or (
            tuple(rect[:2] for rect in progress_rects) == tuple(rect[:2] for rect in last_rects)
        )
        stale = not workflow and (moment - self._last_draw) >= BANNER_REDRAW_SECONDS
        if (
            self._visible
            and not stale
            and text == self._last_text
            and box == self._last_box
            and parent == self._last_parent
            and self.spec.rgb == self._last_rgb
            and (not workflow or same_bar_layout)
        ):
            if progress_rects != last_rects:
                self._paint_progress(progress_rects)
            print(box_width)
            return box_width
        place_x, place_y = box_x, box_y
        if parent is not None and offset is not None:
            place_x, place_y = box_x - offset[0], box_y - offset[1]
        self._line_height = line_height
        pixmap = self.display.create_banner_pixmap(self.win, box_width, box_height) if workflow else 0
        if pixmap:
            self.display.set_banner_drawable(self._draw, pixmap)
            self._paint_workflow(pixmap, progress_rects, text, ascent, box_width, box_height, collapsed)
            self.display.set_banner_drawable(self._draw, self.win)
        background = self.spec.background_rgb if isinstance(self.spec, BannerSpec) else BANNER_BG_RGB
        self.display.place(
            self.win,
            place_x,
            place_y,
            box_width,
            box_height,
            background,
            BANNER_OPACITY,
            parent=parent if offset is not None else None,
            background_pixmap=pixmap,
        )
        if workflow and not pixmap:
            self._paint_workflow(self.win, progress_rects, text, ascent, box_width, box_height, collapsed)
        elif not workflow:
            self._paint(text, ascent)
            if isinstance(self.spec, BannerSpec) and self.spec.cycle_forever:
                self.display.paint_rect_outline(
                    self.win,
                    box_width,
                    box_height,
                    CODEX_FAILOVER_FOREVER_RGB,
                    FAILOVER_OUTLINE_THICKNESS,
                )
            if isinstance(self.spec, BannerSpec) and self.spec.preferred:
                self.display.paint_progress(
                    self.win, ((0, box_height - 2, box_width, 2, CX_PRIORITY_UNDERLINE_RGB),),
                )
        self._last_text = text
        self._last_box = box
        self._last_parent = parent
        self._last_rgb = tuple(self.spec.rgb)  # type: ignore[assignment]
        self._last_draw = moment
        self._visible = True
        print(box_width)
        return box_width

    def _paint_workflow(
        self, drawable: int, rectangles: tuple, text: str, ascent: int,
        width: int, height: int, collapsed: bool,
    ) -> None:
        """Compose the progress bar, caption and collapse chevron.

        Parameters: self - banner host; drawable - X11 window or pixmap;
            rectangles - progress segments; text - lines to draw; ascent -
            font baseline; width - panel width; height - panel height;
            collapsed - whether to show the chevron.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} drawable={drawable} rectangles={rectangles} "
              f"text={text} ascent={ascent} width={width} height={height} collapsed={collapsed}")
        self._paint_progress(rectangles, drawable)
        self._paint(text, ascent)
        if collapsed and width >= 7:
            center = width // 2
            self.display.paint_progress(drawable, tuple(
                (center + dx, height + dy, length, 1, self.spec.rgb)
                for dx, dy, length in ((-3, -3, 2), (2, -3, 2), (-2, -2, 2), (1, -2, 2), (-1, -1, 3))
            ))
        print(None)

    def _paint_progress(self, rectangles: tuple, drawable: int | None = None) -> None:
        """Paint and remember bar pixels without moving or clearing the panel.

        Parameters: self - banner host; rectangles - bar offsets, widths, colors;
            drawable - target pixmap, or None to paint the visible window.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} rectangles={rectangles} drawable={drawable}")
        self.display.paint_progress(self.win if drawable is None else drawable, tuple(
            (BANNER_PAD_X + left, BANNER_PAD_Y, length, 8, rgb)
            for left, length, rgb in rectangles))
        self._last_progress_rects = rectangles
        print(None)

    def _paint(self, text: str, ascent: int) -> None:
        """Draw each line onto the current Xft banner drawable.

        Parameters: self - banner host; text - rendered banner or workflow caption;
            ascent - font baseline offset.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} text={text} ascent={ascent}")
        font = self.display.xft_font()
        if font is None or self._draw is None or _XFT is None or self.spec is None:
            print(None)
            return
        for index, line in enumerate(text.splitlines()):
            runs = [(line, self.spec.rgb)]
            if isinstance(self.spec, AgeSpec):
                badges, separator, clock = line.partition(" · ")
                if separator and badges.startswith(("↑", "↓")):
                    runs = [
                        (f"{badge} ", UNPUSHED_COUNT_RGB if badge.startswith("↑") else BEHIND_COUNT_RGB)
                        for badge in badges.split()
                    ]
                    runs.append((f"· {clock}", self.spec.rgb))
            prefix = ""
            baseline = (BANNER_PAD_Y + ascent + index * self._line_height
                        + (WORKFLOW_TEXT_OFFSET if isinstance(self.spec, WorkflowProgressSpec) else 0))
            for run, rgb in runs:
                extents = self.display.text_extents(prefix) if prefix else None
                color = self.display.xft_color(rgb)
                if color is not None:
                    encoded = run.encode("utf-8")
                    _XFT.XftDrawStringUtf8(
                        self._draw, ctypes.byref(color), font,
                        BANNER_PAD_X + (extents[0] if extents else 0),
                        baseline, encoded, len(encoded),
                    )
                prefix += run
        _X11.XFlush(self.display.dpy)
        print(None)

    def hide(self) -> None:
        """Unmap the banner and forget its placement state.

        Parameters: self - terminal banner host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self._visible:
            _X11.XUnmapWindow(self.display.dpy, self.win)
            _X11.XFlush(self.display.dpy)
        self._visible = False
        self._last_box = None
        self._last_parent = None
        if self._click_window:
            self._apply_click_grab()
        print(None)

    def destroy(self) -> None:
        """Destroy the banner window and release its draw context.

        Parameters: self - terminal banner host.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._destroy_draw()
        if self._click_window:
            try:
                _X11.XUngrabButton(self.display.dpy, 1, ANY_MODIFIER, self._click_window)
            except Exception:
                pass
            self._click_window = 0
        if self.win:
            self.display.destroy(self.win)
        self.win = 0
        self._visible = False
        print(None)


class ReadyGlowJournal:
    """Persist accepted completion identities and focus acknowledgement.

    The helper writes only on a new completion or acknowledgement; geometry
    and animation ticks leave the state file untouched. Replacing the helper
    preserves unread completions without replaying already selected ones.
    """

    def __init__(self, path: Path | None = None) -> None:
        """Load state from the tracker directory, or an isolated test path."""
        self.path = path or window_index_path().with_name("ready-outline-state.json")
        self.records: dict[str, dict[str, Any]] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self.records = {
                    note: row for note, row in data.items()
                    if isinstance(row, dict) and isinstance(row.get("completion_id"), str)
                    and isinstance(row.get("unread"), bool)
                }
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            LOGGER.warning("ready glow state read failed path=%s: %s", self.path, exc)

    def restore(self, note_id: str) -> ReadyGlow:
        """Restore a queued unread glow or an acknowledged completion identity."""
        row = self.records.get(note_id, {})
        return ReadyGlow(seen=row.get("completion_id", ""), pending=row.get("unread", False))

    def remember(self, note_id: str, pulse: ReadyGlow) -> None:
        """Atomically save a changed completion or focus acknowledgement."""
        if not pulse.seen:
            return
        row = {"completion_id": pulse.seen,
               "unread": pulse.pending or pulse.started is not None}
        if self.records.get(note_id) == row:
            return
        self.records[note_id] = row
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=self.path.parent,
                prefix=f".{self.path.name}.", delete=False,
            ) as handle:
                temporary = Path(handle.name)
                json.dump(self.records, handle)
            os.replace(temporary, self.path)
            LOGGER.info("ready glow state changed note=%s unread=%s", note_id, row["unread"])
        except OSError as exc:
            LOGGER.warning("ready glow state write failed path=%s: %s", self.path, exc)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as exc:
                    LOGGER.debug("ready glow temporary state cleanup failed: %s", exc)


class WindowIdGlyphHost:
    """White window-id digits with no filled background."""

    def __init__(self, display: X11Display, note_id: str) -> None:
        """Create a glyph host that opens its window on the first paint.

        Parameters: self - the glyph host; display - shared X11 display;
            note_id - outline id this number belongs to.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} display={display} note_id={note_id}")
        self.display = display
        self.note_id = note_id
        self.win = 0
        self._draw: Any = None
        self._ink_pixmap = 0
        self._visible = False
        self._last_paint: Any = None
        self._last_parent: int | None = None
        print(None)

    def _ensure_window(self) -> bool:
        """Create the shaped glyph window when it is missing.

        Parameters: self - the glyph host.

        Returns: True when a usable window exists.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self.display.window_exists(self.win):
            print(True)
            return True
        if _XFT is None or self.display.xft_font() is None:
            print(False)
            return False
        self._destroy_draw()
        self.win = self.display.create_glyph_window()
        self._draw = _XFT.XftDrawCreate(
            self.display.dpy, Window(self.win), self.display.visual, self.display.cmap
        )
        self._visible = False
        self._last_paint = None
        result = bool(self._draw)
        print(result)
        return result

    def _destroy_draw(self) -> None:
        """Release the Xft draw context if one exists.

        Parameters: self - the glyph host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self._draw and _XFT is not None:
            _XFT.XftDrawDestroy(self._draw)
        self._draw = None
        print(None)

    def place(
        self,
        paint: Any,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> Any:
        """Draw the white digits at the paint origin, or hide them.

        Parameters: self - the glyph host; paint - unfilled white paint, or
            None; parent - frame window to adopt; offset - parent geometry
            for parent-relative coordinates.

        Returns: the paint that was drawn, or None when nothing is shown.
        """
        print(
            f"self={object.__repr__(self)} paint={paint} "
            f"parent={parent} offset={offset}"
        )
        if paint is None or not self._ensure_window():
            self.hide()
            print(None)
            return None
        extents = self.display.text_extents(paint.text)
        if not extents:
            self.hide()
            print(None)
            return None
        text_width, line_height, ascent = extents
        place_x, place_y = int(paint.x), int(paint.y)
        if parent is not None and offset is not None:
            place_x, place_y = place_x - offset[0], place_y - offset[1]
        same = (
            self._visible
            and self._last_paint == paint
            and self._last_parent == parent
        )
        if not same:
            self.display.place_glyph(
                self.win,
                place_x,
                place_y,
                max(1, text_width),
                max(1, line_height),
                parent=parent if offset is not None else None,
            )
            pixmap = self.display.show_ink_glyph(
                self.win,
                paint.text,
                ascent,
                max(1, text_width),
                max(1, line_height),
                self._ink_pixmap,
            )
            if not pixmap:
                self.hide()
                print(None)
                return None
            self._ink_pixmap = pixmap
            self._last_paint = paint
            self._last_parent = parent
            self._visible = True
        print(paint)
        return paint

    def hide(self) -> None:
        """Unmap the glyph window.

        Parameters: self - the glyph host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.win and self._visible:
            _X11.XUnmapWindow(self.display.dpy, self.win)
            _X11.XFlush(self.display.dpy)
        self._visible = False
        self._last_paint = None
        self._last_parent = None
        print(None)

    def destroy(self) -> None:
        """Destroy the glyph window and release its draw context.

        Parameters: self - the glyph host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._destroy_draw()
        if self._ink_pixmap:
            _X11.XFreePixmap(self.display.dpy, Window(int(self._ink_pixmap)))
            self._ink_pixmap = 0
        if self.win:
            self.display.destroy(self.win)
        self.win = 0
        self._visible = False
        self._last_paint = None
        print(None)


class OutlineFrameHost:
    """Four solid X11 strips for one note."""

    EDGES = ("top", "bottom", "left", "right")

    def __init__(
        self, display: X11Display, spec: FrameSpec,
        *, ready_journal: ReadyGlowJournal | None = None,
    ) -> None:
        """Create the four edge strip windows for one note's frame.

        Parameters: self - the frame host; display - shared X11 display;
            spec - initial color, opacity, and thickness; ready_journal -
            durable completion store, or None.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} display={display} spec={spec} "
            f"ready_journal={ready_journal}"
        )
        self.display = display
        self.spec = spec
        self.ready_journal = ready_journal
        self.ready_glow = ready_journal.restore(spec.note_id) if ready_journal else ReadyGlow()
        self.ready_glow.offer(spec.completion_id, wall_time=time.time())
        self._remember_ready_glow()
        self.wins: dict[str, int] = {
            name: display.create_strip(spec.rgb, spec.opacity) for name in self.EDGES
        }
        self.last_frame: tuple[int, int, int, int] | None = None
        # Full last-applied appearance (geometry + color + parent). Used to
        # skip X11 re-clear/raise on stable poll ticks (green DONE flash).
        self.last_place_key: OutlinePlaceKey | None = None
        # Focus hides only these colored edge strips; status labels remain.
        self._outline_visible = True
        self._warned_no_sibling = False
        self.index = TerminalBannerHost(display, spec.note_id, align="left")
        self.banner = TerminalBannerHost(display, spec.note_id, align="left")
        self.age = TerminalBannerHost(
            display,
            spec.note_id,
            align="right",
            reserve=titlebar_button_zone_px(),
        )
        self.review = TerminalBannerHost(display, spec.note_id, align="right")
        self.tags = TerminalBannerHost(
            display,
            spec.note_id,
            align="right",
            reserve=titlebar_button_zone_px(),
        )
        self.workflow = TerminalBannerHost(
            display, spec.note_id, align="right", y_offset=WORKFLOW_PANEL_TOP
        )
        self.workflow_project = ""
        self._workflow_checked_at = 0.0
        self.display_id: int | None = None
        self.window_id = WindowIdGlyphHost(display, spec.note_id)
        print(None)

    def update_spec(self, spec: FrameSpec) -> None:
        """Replace the frame's appearance spec; applied on the next ``place`` call."""
        self.spec = spec
        self.ready_glow.offer(spec.completion_id, wall_time=time.time())
        self._remember_ready_glow()

    def _remember_ready_glow(self) -> None:
        """Save transition state only; the journal skips unchanged poll samples."""
        journal = getattr(self, "ready_journal", None)
        if journal is not None:
            journal.remember(self.spec.note_id, self.ready_glow)

    def set_banner(self, banner: BannerSpec | None) -> None:
        """Set (or clear) the countdown shown at the frame's top-left corner."""
        self.banner.update_spec(banner)

    def set_clickable(self, enabled: bool) -> None:
        """Set whether the top-left CX banner accepts failover clicks.

        Parameters: self - the frame host; enabled - click-target state from
            the tracker's ``CLICKABLE`` line.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} enabled={enabled}")
        self.banner.set_clickable(enabled)
        print(None)

    def set_index(self, index: IndexSpec | None) -> None:
        """Set (or clear) the workspace number badge left of the CX banner."""
        self.index.update_spec(index)

    def set_age(self, age: AgeSpec | None) -> None:
        """Set the top-right activity metadata and its outgoing commit action.

        Parameters: self - terminal frame; age - clock and Git counts or None.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} age={age}")
        self.age.update_spec(age)
        pending = age is not None and bool(age.unpushed)
        self.review.update_spec(ReviewBadgeSpec("REVIEW", 0, (255, 255, 255)) if pending else None)
        self.review.set_clickable(pending)
        print(None)

    def set_tags(self, tags: TagsSpec | None) -> None:
        """Set (or clear) the tags box immediately left of the age label.

        An empty spec hides the box on the next place so it takes no width.
        Tag names are never logged — only the note id and count.
        """
        previous = self.tags.spec
        self.tags.update_spec(tags)
        count = len(tags.names) if tags is not None else 0
        shown = bool(tags is not None and tags.text())
        was_shown = bool(previous is not None and previous.text())
        if shown and not was_shown:
            LOGGER.info("tags set note=%s count=%s", self.spec.note_id, count)
        elif not shown and was_shown:
            LOGGER.info("tags cleared note=%s", self.spec.note_id)
        elif shown and previous != tags:
            LOGGER.info("tags refreshed note=%s count=%s", self.spec.note_id, count)

    def set_workflow_project(self, project_path: str) -> None:
        """Select a workflow source and show its initial state immediately.

        Parameters: self - terminal frame; project_path - launch repo or plan path.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} project_path={project_path}")
        if project_path == self.workflow_project:
            print(None)
            return
        if self.workflow._workflow_click_window:
            self.workflow._set_workflow_clickable(False)
        self.workflow_project = project_path
        self._workflow_checked_at = float("-inf")
        self._refresh_workflow()
        print(None)

    def _refresh_workflow(self) -> None:
        """Refresh measured progress and this session's saved skill-read list.

        Parameters: self - terminal frame owning the assigned workflow source.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        now = time.monotonic()
        signature = workflow_file_signature(self.workflow_project) if self.workflow_project else None
        if (now - self._workflow_checked_at < 0.5
                and signature == getattr(self, "_workflow_signature", None)):
            print(None)
            return
        self._workflow_checked_at = now
        self._workflow_signature = signature
        progress = read_workflow_progress(self.workflow_project) if self.workflow_project else WorkflowProgress()
        tasks = progress.tasks
        estimate = read_plan_estimate(self.workflow_project) if tasks else {}
        estimate_label = str(estimate.get("label") or "") if progress.stage not in {"Complete", "Interrupted"} else ""
        summaries = read_workflow_code_summaries(self.workflow_project) if tasks else ()
        skills = tuple(workflow_skill_reads(self.workflow_project))
        next_spec = (WorkflowProgressSpec(tasks, progress.microsteps, estimate_label=estimate_label, code_summaries=summaries,
                                         ended=progress.ended, unreported=progress.unreported,
                                         skip_reason=progress.skip_reason, feature_estimates=estimate.get('feature_estimates'),
                                         loaded_skills=skills, interaction_mode=progress.interaction_mode,
                                         interaction_state=progress.interaction_state, task_pending=progress.task_pending,
                                         checkpoint_due=progress.checkpoint_due)
                     if tasks else WorkflowProgressSpec((), awaiting_plan=True, awaiting_update=progress.awaiting_update,
                                                        loaded_skills=skills, interaction_mode=progress.interaction_mode,
                                                        interaction_state=progress.interaction_state)
                     if self.workflow_project else None)
        if next_spec != self.workflow.spec:
            self.workflow.update_spec(next_spec)
        print(None)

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

    def _set_outline_visible(self, visible: bool) -> None:
        """Change colored-edge visibility without hiding the status labels."""
        previous = getattr(self, "_outline_visible", True)
        if previous == visible:
            return
        if not visible:
            for win in self.wins.values():
                _X11.XUnmapWindow(self.display.dpy, win)
            _X11.XFlush(self.display.dpy)
        self._outline_visible = visible
        LOGGER.debug(
            "outline border visibility changed note=%s visible=%s",
            self.spec.note_id,
            visible,
        )

    def place(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        *,
        focused_toplevel: int | None = None,
    ) -> None:
        """Place status strips, retaining a red inner lane on focused blockers.

        Parameters: self - frame host; x - left edge; y - top edge; width - frame width;
            height - frame height; focused_toplevel - selected X11 frame or None.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} x={x} y={y} width={width} height={height} focused_toplevel={focused_toplevel}")
        # Inside the frame: Super+T packs windows edge-to-edge; outside strips
        # spill into neighbors and look like a broken double border.
        rects = edge_strip_rects(
            x, y, width, height, self.spec.thickness, outside=False
        )
        if not rects:
            self.hide()
            print(None)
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
        pulse = getattr(self, "ready_glow", None)
        if pulse is None:
            pulse = self.ready_glow = ReadyGlow()
        previous_mode = (
            "focused" if pulse.focus_started is not None
            else "unread" if pulse.started is not None else "off"
        )
        glow_opacity = pulse.sample(
            self.spec.completion_id,
            focused=focused_toplevel is not None and parent == focused_toplevel,
            now=time.monotonic(), wall_time=time.time(),
        )
        self._remember_ready_glow()
        current_mode = (
            "focused" if pulse.focus_started is not None
            else "unread" if pulse.started is not None else "off"
        )
        if current_mode != previous_mode:
            print(f"ready glow changed note={self.spec.note_id} mode={current_mode}")
        focused = focused_toplevel is not None and parent == focused_toplevel
        focused_red = focused and tuple(self.spec.rgb) == (239, 68, 68)
        lane_changed = focused_red != getattr(self, "_focused_red", False)
        self._focused_red = focused_red
        if focused and (glow_opacity is not None or focused_red):
            # The separate GNOME focus indicator is a compositor actor above
            # the client. Its four-pixel teal border covers ACC's outer strip;
            # this inner lane keeps the white completion pulse visible.
            inset = max(4, int(self.spec.thickness))
            inner = edge_strip_rects(
                x + inset, y + inset, width - 2 * inset,
                height - 2 * inset, self.spec.thickness, outside=False,
            )
            if inner:
                rects = inner
        desired = OutlinePlaceKey(
            frame=(int(x), int(y), int(width), int(height)),
            rgb=ready_glow_profile(tuple(self.spec.rgb), glow_opacity, self.spec.thickness)[0]
                if glow_opacity is not None else tuple(self.spec.rgb),
            opacity=float(self.spec.opacity),
            thickness=int(self.spec.thickness),
            parent=int(place_parent) if place_parent is not None else None,
        )
        # The focus selector owns the normal teal outline. A just-acknowledged
        # completion briefly keeps ACC's white pulse visible inside that frame.
        outline_visible = not focused or glow_opacity is not None or focused_red
        if not outline_visible:
            self._set_outline_visible(False)
            self.last_frame = desired.frame
            self.last_place_key = desired
            self._place_labels(x, y, width, height, parent, offset)
            print(None)
            return
        was_outline_visible = getattr(self, "_outline_visible", True)
        if was_outline_visible and not lane_changed and current_mode == previous_mode and not outline_place_needed(
            self.last_place_key, desired
        ):
            # Stable DONE (etc.) poll tick: leave strips alone so the bottom
            # edge does not flash against the tmux status bar. The countdown
            # still ticks — it changes on its own clock, not the frame's.
            self._place_labels(x, y, width, height, parent, offset)
            print(None)
            return
        if (
            was_outline_visible and not lane_changed and self.last_place_key is not None
            and current_mode == previous_mode
            and (glow_opacity is not None or previous_mode != "off")
            and not outline_place_needed(
                replace(self.last_place_key, rgb=desired.rgb, opacity=desired.opacity), desired
            )
        ):
            # Paint the white alpha blend directly; child opacity properties
            # are ignored by Mutter. Keep geometry, mapping, and stacking stable.
            if glow_opacity is not None:
                self._paint_ready_glow(rects, glow_opacity)
            else:
                for win in self.wins.values():
                    self.display.repaint_strip(win, desired.rgb, desired.opacity)
            _X11.XFlush(self.display.dpy)
            self.last_place_key = desired
            self._place_labels(x, y, width, height, parent, offset)
            print(None)
            return
        if parent is None and not self._warned_no_sibling:
            self._warned_no_sibling = True
            print(f"no frame ancestor note={self.spec.note_id} x11_id={self.spec.x11_id}")
        print(f"outline place note={self.spec.note_id} desired={desired}")
        for name, (sx, sy, sw, sh) in rects.items():
            if parent is not None and offset is not None:
                sx, sy = sx - offset[0], sy - offset[1]
            self.display.place(
                self.wins[name],
                sx,
                sy,
                sw,
                sh,
                desired.rgb,
                desired.opacity,
                parent=place_parent,
            )
        self.last_frame = desired.frame
        self.last_place_key = desired
        self._set_outline_visible(True)
        if glow_opacity is not None:
            self._paint_ready_glow(rects, glow_opacity)
            _X11.XFlush(self.display.dpy)
        self._place_labels(x, y, width, height, parent, offset)
        print(None)

    def _paint_ready_glow(
        self, rects: dict[str, tuple[int, int, int, int]], intensity: float,
    ) -> None:
        """Apply the same pulse and inward falloff to all four existing strips."""
        for edge, (_, _, width, height) in rects.items():
            self.display.paint_ready_glow(
                self.wins[edge], edge, width, height, self.spec.rgb, intensity,
            )

    def _place_labels(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> None:
        """Place the corner labels and fit the workflow panel to the console.

        The number badge is placed first because its rendered width decides how
        far the CX/rate-limit banner is indented; the gap between them keeps the
        two boxes visually separate. The window id is then drawn just outside
        that banner. Age is placed next so its width can reserve the tags box
        immediately to its left; a zero-width tags place leaves the age x
        unchanged.

        Parameters: self - the frame host; x - frame left edge; y - frame top
            edge; width - frame width; height - frame height; parent - frame window, or None;
            offset - parent geometry for parent-relative coordinates.

        Returns: None.
        """
        print(
            f"self={object.__repr__(self)} x={x} y={y} width={width} height={height} "
            f"parent={parent} offset={offset}"
        )
        thickness = self.spec.thickness
        badge_width = self.index.place(x, y, width, thickness, parent, offset)
        self.banner.indent = badge_width + INDEX_BADGE_GAP_X if badge_width else 0
        self.banner.place(x, y, width, thickness, parent, offset)
        self._place_window_id(parent, offset)
        age_width = self.age.place(x, y, width, thickness, parent, offset)
        self.review.reserve = self.age.reserve + age_width
        review_width = self.review.place(x, y, width, thickness, parent, offset)
        extra = age_width + review_width
        self.tags.reserve = self.age.reserve + extra + (TAGS_GAP_X if extra else 0)
        self.tags.place(x, y, width, thickness, parent, offset)
        self._refresh_workflow()
        if self.workflow.spec is not None:
            # The frame height includes the title bar. The client size measures
            # the console itself, and the frame still controls the panel anchor.
            client = offset if parent == self.spec.x11_id else self.display.window_geometry(self.spec.x11_id)
            if client is None:
                self.workflow.hide()
            else:
                max_width = client[2] * 3 // 4
                max_height = min(client[3] * 3 // 4, height - self.workflow.y_offset - 2 * thickness)
                self.workflow.place(x, y, width, thickness, parent, offset, max_size=(max_width, max_height))
        print(None)

    def _cx_token_width(self) -> tuple[str, int]:
        """Measure the leading CXn token on this frame's banner.

        Parameters: self - the frame host.

        Returns: the token and its pixel width, or an empty token and zero.
        """
        print(f"self={object.__repr__(self)}")
        spec = self.banner.spec
        if spec is None:
            print(("", 0))
            return "", 0
        try:
            text = str(spec.text(time.time()) or "")
        except Exception:
            text = ""
        first = text.splitlines()[0] if text else ""
        token = cx_indicator_token(first)
        if not token:
            print(("", 0))
            return "", 0
        extents = self.display.text_extents(token)
        width = int(extents[0]) if extents else 0
        print((token, width))
        return token, width

    def _window_id_box(self) -> tuple[int, int, int, int] | None:
        """Choose the box whose right edge anchors the window id.

        Parameters: self - the frame host.

        Returns: the banner box, or a zero-width box at the badge's right edge.
        """
        print(f"self={object.__repr__(self)}")
        banner_box = self.banner._last_box if self.banner._visible else None
        if banner_box is not None:
            print(banner_box)
            return banner_box
        index_box = self.index._last_box if self.index._visible else None
        if index_box is None:
            print(None)
            return None
        box_x, box_y, box_width, box_height = index_box
        box = (box_x + box_width, box_y, 0, box_height)
        print(box)
        return box

    def _place_window_id(
        self,
        parent: int | None,
        offset: tuple[int, int, int, int] | None,
    ) -> None:
        """Paint this frame's display id as white digits beside its identity tag.

        Parameters: self - the frame host; parent - frame window, or None;
            offset - parent geometry for parent-relative coordinates.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} parent={parent} offset={offset}")
        glyph = getattr(self, "window_id", None)
        if glyph is None:
            print(None)
            return None
        token, token_width = self._cx_token_width()
        paint = plan_window_id_paint(
            getattr(self, "display_id", None),
            banner_box=self._window_id_box(),
            cx_text=token,
            cx_text_width=token_width,
            pad_x=BANNER_PAD_X,
            pad_y=BANNER_PAD_Y,
        )
        glyph.place(paint, parent, offset)
        print(None)

    def hide(self) -> None:
        """Unmap all four strips, the corner labels, and the window id.

        Parameters: self - the frame host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self._set_outline_visible(False)
        self.index.hide()
        self.banner.hide()
        self.age.hide()
        self.review.hide()
        self.tags.hide()
        self.workflow.hide()
        glyph = getattr(self, "window_id", None)
        if glyph is not None:
            glyph.hide()
        self.last_frame = None
        self.last_place_key = None
        print(None)

    def destroy(self) -> None:
        """Destroy the strips, the corner labels, and the window id.

        Parameters: self - the frame host.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        for win in self.wins.values():
            self.display.destroy(win)
        self.wins.clear()
        self.index.destroy()
        self.banner.destroy()
        self.age.destroy()
        self.review.destroy()
        self.tags.destroy()
        self.workflow.destroy()
        glyph = getattr(self, "window_id", None)
        if glyph is not None:
            glyph.destroy()
        self.last_frame = None
        self.last_place_key = None
        print(None)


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
        """Open the X11 display and start with no frames and no cached desktop.

        Parameters: self - the outline helper.

        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self.display = X11Display()
        from summary_inline_x11 import InlineSummaryController
        self.summary_editor = InlineSummaryController(self.display, _X11, TerminalBannerHost, BannerSpec)
        self.ready_journal = ReadyGlowJournal()
        self.frames: dict[str, OutlineFrameHost] = {}
        self._current_desktop_cache: int | None = None
        self._focused_toplevel_cache: int | None = self.display.focused_toplevel()
        # Last per-workspace numbering, kept only to log real changes instead
        # of every poll.
        self._index_map: dict[str, int] = {}
        # Last numbering handed to the focus hotkeys, so the state file is
        # rewritten on real changes only (see :meth:`_publish_indexes`).
        self._published_index_signature: tuple[
            tuple[str, int, int, int | None, int | None], ...
        ] = ()
        # Banners can be pushed before (or after) the frame they belong to, so
        # the latest one per note is remembered and re-applied on UPSERT.
        self._banners: dict[str, BannerSpec] = {}
        # Same late/early arrival for the CX-banner click-target flag.
        self._clickable: dict[str, bool] = {}
        # Same late/early arrival problem for the top-right activity age.
        self._ages: dict[str, AgeSpec] = {}
        # And for the tags box left of that age label.
        self._tags: dict[str, TagsSpec] = {}
        self._workflows: dict[str, str] = {}
        self._in_progress: dict[str, bool] = {}
        self._progress_seen: set[str] = set()
        self._published_cli_signature: tuple[tuple[str, int], ...] = ()
        print(None)

    def run(self) -> int:
        """Block on stdin and poll terminal geometry and summary input.

        Parameters: self - the helper application.
        Returns: zero after clean shutdown.
        """
        print(f"self={object.__repr__(self)}")
        stdin_fd = sys.stdin.fileno()
        buffer = ""
        last_poll = 0.0
        while True:
            self.summary_editor.poll(self.frames, self._place_host)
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
                        self.summary_editor.finish()
                        self._shutdown()
                        print(0)
                        return 0
        self.summary_editor.finish()
        self._shutdown()
        print(0)
        return 0

    def _handle_line(self, line: str) -> bool:
        """Handle one protocol line.

        Parameters: self - the outline helper; line - one stdin protocol line.

        Returns: True when the helper should quit.
        """
        print(f"self={object.__repr__(self)} line={line}")
        parts = line.strip().split()
        if not parts:
            print(False)
            return False
        cmd = parts[0].upper()
        if cmd == "QUIT":
            print(True)
            return True
        if cmd == "CLEAR":
            for host in list(self.frames.values()):
                host.destroy()
            self.frames.clear()
            self._banners.clear()
            self._clickable.clear()
            self._ages.clear()
            self._tags.clear()
            self._workflows.clear()
            self._in_progress.clear()
            self._progress_seen.clear()
            print(False)
            return False
        if cmd == "REMOVE" and len(parts) >= 2:
            host = self.frames.pop(parts[1], None)
            self._banners.pop(parts[1], None)
            self._clickable.pop(parts[1], None)
            self._ages.pop(parts[1], None)
            self._tags.pop(parts[1], None)
            self._workflows.pop(parts[1], None)
            self._in_progress.pop(parts[1], None)
            self._progress_seen.discard(parts[1])
            if host is not None:
                host.destroy()
            print(False)
            return False
        if cmd == "PROGRESS" and len(parts) >= 3:
            self._handle_progress(parts)
            print(False)
            return False
        if cmd == "LABEL" and len(parts) >= 3:
            self._handle_label(parts)
            print(False)
            return False
        if cmd == "CLICKABLE" and len(parts) >= 3:
            self._handle_clickable(parts)
            print(False)
            return False
        if cmd == "AGE" and len(parts) >= 3:
            self._handle_age(parts)
            print(False)
            return False
        if cmd == "TAGS" and len(parts) >= 3:
            self._handle_tags(parts)
            print(False)
            return False
        if cmd == "WORKFLOW" and len(parts) >= 3:
            self._handle_workflow(parts)
            print(False)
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
                print(False)
                return False
            spec = FrameSpec(
                note_id=note_id,
                x11_id=x11_id,
                rgb=(r, g, b),
                opacity=opacity,
                thickness=thickness,
                completion_id=parts[8] if len(parts) > 8 else "",
            )
            host = self.frames.get(note_id)
            if host is None:
                host = OutlineFrameHost(
                    self.display, spec, ready_journal=getattr(self, "ready_journal", None),
                )
                self.frames[note_id] = host
            else:
                host.update_spec(spec)
            host.set_banner(self._banners.get(note_id))
            host.set_clickable(self._clickable.get(note_id, False))
            host.set_age(self._ages.get(note_id))
            host.set_tags(self._tags.get(note_id))
            host.set_workflow_project(self._workflows.get(note_id, ""))
            self._place_host(host)
        print(False)
        return False

    def _handle_progress(self, parts: list[str]) -> None:
        """Remember whether one outlined window is still in progress.

        Parameters: self - the outline helper; parts - whitespace-split
            PROGRESS line.

        Returns: None.
        """
        print(f"self={object.__repr__(self)} parts={parts}")
        note_id = parts[1]
        flag = parts[2] == "1"
        self._progress_seen.add(note_id)
        self._in_progress[note_id] = flag
        print(None)

    def _handle_workflow(self, parts: list[str]) -> None:
        """Remember the project path even when its frame has not arrived yet."""
        note_id = parts[1]
        project = ""
        if parts[2] != "-":
            try:
                project = base64.b64decode(parts[2], validate=True).decode("utf-8")
            except (ValueError, UnicodeError, binascii.Error):
                return
            if not Path(project).is_absolute():
                return
        if project:
            self._workflows[note_id] = project
        else:
            self._workflows.pop(note_id, None)
        host = self.frames.get(note_id)
        if host is not None:
            host.set_workflow_project(project)
            self._place_host(host)

    def _handle_label(self, parts: list[str]) -> None:
        """Apply one ``LABEL`` protocol line.

        ``LABEL <note_id> -`` clears the banner; otherwise the line carries
        ``<r> <g> <b> <deadline_epoch> <base64 prefix>`` and the helper renders
        the prefix plus a locally-recomputed countdown to that deadline.
        The optional pair carries the CX priority flag and automatic destination.

        Parameters: self - outline helper; parts - whitespace-split LABEL command.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} parts={parts}")
        note_id = parts[1]
        spec: BannerSpec | None = None
        if parts[2] != "-":
            if len(parts) not in (7, 9):
                print(None)
                return
            try:
                rgb = (
                    max(0, min(255, int(parts[2]))),
                    max(0, min(255, int(parts[3]))),
                    max(0, min(255, int(parts[4]))),
                )
                deadline = int(float(parts[5]))
                prefix = base64.b64decode(parts[6]).decode("utf-8", "replace")
            except (ValueError, binascii.Error):
                print(None)
                return
            preferred = False
            fallback = ""
            if len(parts) == 9:
                if parts[7] not in ("0", "1") or not re.fullmatch(r"-|CX[1-9][0-9]*", parts[8]):
                    print(None)
                    return
                preferred = parts[7] == "1"
                fallback = "" if parts[8] == "-" else parts[8]
            spec = BannerSpec(prefix.strip(), deadline, rgb, preferred=preferred, fallback=fallback)
        if spec is None:
            self._banners.pop(note_id, None)
        else:
            self._banners[note_id] = spec
        host = self.frames.get(note_id)
        if host is not None:
            host.set_banner(spec)
            self._place_host(host)
        print(None)

    def _handle_clickable(self, parts: list[str]) -> None:
        """Apply one ``CLICKABLE`` protocol line.

        ``CLICKABLE <note_id> 1`` makes the frame's top-left CX banner grab
        left-clicks (plain or Alt-modified; both cycle only this console) and
        record them for the tracker; ``0`` releases the grab.
        The flag is remembered so a late-arriving UPSERT re-applies it.

        Args:
            parts: Whitespace-split protocol line.
        """
        print(f"self={object.__repr__(self)} parts={parts}")
        note_id = parts[1]
        enabled = parts[2] == "1"
        if enabled:
            self._clickable[note_id] = True
        else:
            self._clickable.pop(note_id, None)
        host = self.frames.get(note_id)
        if host is not None:
            host.set_clickable(enabled)
            self._place_host(host)
        print(None)

    def _handle_age(self, parts: list[str]) -> None:
        """Apply an AGE protocol line to the helper's titlebar state.

        Parameters: self - outline helper; parts - tokens from the AGE line,
            including optional mode, behind count, forecast, and unpushed count.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}, parts={parts}")
        note_id = parts[1]
        spec: AgeSpec | None = None
        if parts[2] != "-":
            if len(parts) < 6:
                print(None)
                return
            try:
                rgb = (
                    max(0, min(255, int(parts[2]))),
                    max(0, min(255, int(parts[3]))),
                    max(0, min(255, int(parts[4]))),
                )
                since = int(float(parts[5]))
            except ValueError:
                print(None)
                return
            mode = parts[6].strip().lower() if len(parts) > 6 else ""
            try:
                behind = max(int(parts[7]), 0) if len(parts) > 7 else None
            except ValueError:
                behind = None
            estimate_label = ""
            if len(parts) > 8 and parts[8] != "-":
                try:
                    estimate_label = base64.b64decode(parts[8], validate=True).decode("utf-8")
                except (ValueError, UnicodeError):
                    print(None)
                    return
            try:
                unpushed = max(int(parts[9]), 0) if len(parts) > 9 else None
            except ValueError:
                unpushed = None
            spec = AgeSpec(
                unpushed=unpushed,
                estimate_label=estimate_label,
                behind=behind, since=since, rgb=rgb, running=mode == "run",
                waiting_reset=mode == "wait", paused=mode == "pause",
            )
        if spec is None:
            self._ages.pop(note_id, None)
        else:
            self._ages[note_id] = spec
        host = self.frames.get(note_id)
        if host is not None:
            host.set_age(spec)
            self._place_host(host)
        print(None)

    def _handle_tags(self, parts: list[str]) -> None:
        """Apply one ``TAGS`` protocol line.

        ``TAGS <note_id> -`` clears the box; otherwise the line carries
        ``<r> <g> <b> <base64 names>`` and the helper paints those names in
        their own box left of the age label.

        Args:
            parts: Whitespace-split protocol line.
        """
        note_id = parts[1]
        spec: TagsSpec | None = None
        if parts[2] != "-":
            if len(parts) < 6:
                return
            try:
                rgb = (
                    max(0, min(255, int(parts[2]))),
                    max(0, min(255, int(parts[3]))),
                    max(0, min(255, int(parts[4]))),
                )
                label = base64.b64decode(parts[5]).decode("utf-8", "replace").strip()
            except (ValueError, binascii.Error):
                return
            names = tuple(
                part.strip() for part in label.split(" · ") if part.strip()
            )
            if names:
                spec = TagsSpec(names=names, rgb=rgb)
        if spec is None:
            self._tags.pop(note_id, None)
        else:
            self._tags[note_id] = spec
        host = self.frames.get(note_id)
        if host is not None:
            host.set_tags(spec)
            self._place_host(host)

    def _sample_host(
        self, host: OutlineFrameHost
    ) -> tuple[int | None, tuple[int, int, int, int] | None]:
        """Read one frame's workspace and visible box from X11.

        Both reads cost a round trip, so a poll samples every frame once and
        hands the result to :meth:`_place_host` and :meth:`_apply_indexes`
        instead of asking X11 twice.

        Args:
            host: Frame host to sample.

        Returns:
            ``(desktop, (x, y, width, height))``; either element is ``None``
            when X11 could not answer (window gone, unmapped, no xdotool).
        """
        geom = read_window_geometry(host.spec.x11_id)
        if geom is None:
            return (None, None)
        return (read_window_desktop(host.spec.x11_id), geom)

    def _apply_indexes(
        self,
        samples: dict[str, tuple[int | None, tuple[int, int, int, int] | None]],
    ) -> None:
        """Re-number every tracked frame ``1..N`` inside its own workspace.

        Recomputed from the same live samples that place the strips, so a
        retile, a drag, or a move to another workspace renumbers the badges on
        the very next poll with no extra X11 traffic. The monitor layout joins
        them so a head is numbered out completely before the next one starts.

        Args:
            samples: Per-note ``(desktop, geometry)`` from :meth:`_sample_host`.
        """
        windows = assign_monitor_ranks(
            grid_windows_from_samples(samples), self.display.monitor_layout()
        )
        indexes = assign_workspace_indexes(windows)
        monitors = {window.key: window.monitor for window in windows}
        if indexes != self._index_map:
            LOGGER.debug("outline window indexes changed: %s", indexes)
            self._index_map = indexes
        for note_id, host in self.frames.items():
            number = indexes.get(note_id)
            host.set_index(IndexSpec(number=number) if number else None)
        self._publish_indexes(indexes, samples, monitors)

    def _publish_indexes(
        self,
        indexes: dict[str, int],
        samples: dict[str, tuple[int | None, tuple[int, int, int, int] | None]],
        monitors: dict[str, int | None] | None = None,
    ) -> None:
        """Share the current numbering with the ``Ctrl+Super+N`` focus hotkeys.

        The hotkey process is short-lived and must resolve exactly the number
        the operator sees, so the helper publishes rather than letting a second
        enumeration guess. Only real changes are written: the poll runs at
        monitor refresh rate and must not rewrite a state file every frame.

        Args:
            indexes: Note id → 1-based workspace number.
            samples: Per-note ``(desktop, geometry)`` from :meth:`_sample_host`.
            monitors: Note id → monitor rank, so the arrow hotkeys walk the
                same per-head grid the numbers came from. None when the layout
                was not consulted.
        """
        ranks = monitors or {}
        published: list[IndexedWindow] = []
        for note_id, host in self.frames.items():
            number = indexes.get(note_id)
            desktop, geom = samples.get(note_id, (None, None))
            if not number or geom is None:
                continue
            x, y, width, height = geom
            published.append(
                IndexedWindow(
                    note_id=note_id,
                    number=number,
                    x11_id=host.spec.x11_id,
                    desktop=desktop,
                    x=x,
                    y=y,
                    width=width,
                    height=height,
                    monitor=ranks.get(note_id),
                )
            )
        signature = tuple(
            (
                window.note_id,
                window.number,
                window.x11_id,
                window.desktop,
                window.monitor,
            )
            for window in published
        )
        if signature == self._published_index_signature:
            return
        self._published_index_signature = signature
        if publish_window_index(published):
            LOGGER.debug("published window numbering count=%d", len(published))
        else:
            LOGGER.warning("window numbering publish failed count=%d", len(published))

    def _apply_cli_ids(
        self,
        samples: dict[str, tuple[int | None, tuple[int, int, int, int] | None]],
    ) -> tuple[tuple[str, int], ...]:
        """Number every outlined frame and store each display id on its host.

        Parameters: self - the outline helper; samples - per-note desktop and
            geometry from the current poll.

        Returns: the published (instance id, display id) pairs.
        """
        print(f"self={object.__repr__(self)} samples={samples}")
        rows = []
        for note_id, host in self.frames.items():
            desktop, geom = samples.get(note_id, (None, None))
            if geom is None:
                host.display_id = None
                continue
            seen = note_id in self._progress_seen
            in_progress = self._in_progress[note_id] if seen else True
            x, y, _width, _height = geom
            rows.append({
                "note_id": note_id,
                "desktop": desktop,
                "x": x,
                "y": y,
                "in_progress": in_progress,
            })
        numbered = assign_present_cli_window_ids(rows)
        by_id = {
            str(row["instance_id"]): int(row["display_id"])
            for row in numbered
        }
        for note_id, host in self.frames.items():
            host.display_id = by_id.get(note_id)
        signature = tuple(sorted(by_id.items()))
        if signature != self._published_cli_signature:
            self._published_cli_signature = signature
            publish_cli_window_ids(numbered)
        print(signature)
        return signature

    def _place_host(
        self,
        host: OutlineFrameHost,
        sample: tuple[int | None, tuple[int, int, int, int] | None] | None = None,
    ) -> bool:
        """Place overlays only for a visible terminal on the current workspace.

        Mutter can keep an iconic X11 client and its frame mapped for previews.
        Respect the client window's hidden state separately from its geometry.
        The focused terminal retains labels while its colored edges yield to the selector.

        Parameters: self - the outline helper; host - the frame to place;
            sample - optional pre-read desktop and frame geometry.
        Returns: True when the frame geometry jumped (Super+T-sized retile).
        """
        print(f"self={object.__repr__(self)} host={host} sample={sample}")
        window_desktop, geom = self._sample_host(host) if sample is None else sample
        if geom is None:
            host.hide()
            print(False)
            return False
        current_desktop = self._current_desktop_cache
        if current_desktop is None:
            current_desktop = read_current_desktop()
            self._current_desktop_cache = current_desktop
        on_workspace = outline_visible_on_workspace(window_desktop, current_desktop)
        hidden = on_workspace and self.display.window_is_hidden(host.spec.x11_id)
        if not on_workspace or hidden:
            if hidden and self.summary_editor.host is host:
                self.summary_editor.finish()
            host.hide()
            print(False)
            return False
        jumped = geometry_delta_large(host.last_frame, geom)
        host.place(*geom, focused_toplevel=self._focused_toplevel_cache)
        print(jumped)
        return jumped

    def _place_all(self) -> bool:
        """Sample every frame once, renumber the badges, and place the strips.

        Parameters: self - the outline helper.

        Returns: True when any frame's geometry jumped.
        """
        print(f"self={object.__repr__(self)}")
        samples = {
            note_id: self._sample_host(host)
            for note_id, host in list(self.frames.items())
        }
        self._apply_indexes(samples)
        self._apply_cli_ids(samples)
        jumped = False
        for note_id, host in list(self.frames.items()):
            if self._place_host(host, samples.get(note_id)):
                jumped = True
        print(jumped)
        return jumped

    def _poll_geometries(self) -> None:
        """Re-sample every frame's window geometry and re-place strips that moved."""
        # Refresh current desktop each poll so workspace switches hide strips.
        self._current_desktop_cache = read_current_desktop()
        # ACC colored outlines yield to the selector only for the focused
        # tracked terminal; an unresolved X11 focus fails open to ACC colors.
        self._focused_toplevel_cache = self.display.focused_toplevel()
        # Super+T move_resize_frame batches: immediately re-sample once so
        # strips catch the settled frame without waiting another full poll.
        if self._place_all():
            self._place_all()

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
