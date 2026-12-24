"""kitty_outline_helper.py — X11/Xft/Xinerama ctypes bindings, error handler and frame spec.
"""
from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass, replace
from typing import Any, Callable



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
_X11.XGetSelectionOwner.argtypes = [DisplayPtr, Atom]
_X11.XGetSelectionOwner.restype = Window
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
_X11.XTranslateCoordinates.argtypes = [
    DisplayPtr,
    Window,
    Window,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(Window),
]
_X11.XTranslateCoordinates.restype = ctypes.c_int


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
_X11.XFillArc.argtypes = [
    DisplayPtr, Window, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
    ctypes.c_uint, ctypes.c_uint, ctypes.c_int, ctypes.c_int,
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
