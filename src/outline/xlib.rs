//! Loads the X11 drawing libraries when the helper starts.
//!
//! Xft draws the text and works only on an Xlib connection, so all drawing uses
//! Xlib. Loading at run time needs no development packages to build.

use std::ffi::{c_char, c_int, c_long, c_uint, c_ulong, c_void};

pub type Dpy = *mut c_void;
pub type Window = c_ulong;
type Ptr = *mut c_void;

/// Declare a library as a table of its functions.
macro_rules! library {
    ($(#[$note:meta])* $table:ident { $($name:ident($($kind:ty),*) $(-> $result:ty)?;)* }) => {
        $(#[$note])*
        #[allow(non_snake_case)]
        pub struct $table {
            $(pub $name: unsafe extern "C" fn($($kind),*) $(-> $result)?,)*
        }

        impl $table {
            /// Load the library and find every function.
            ///
            /// Parameters: files - library names in order of preference.
            /// Returns: the table, or nothing when a library or function is missing.
            pub fn load(files: &[&std::ffi::CStr]) -> Option<Self> {
                // SAFETY: the declared types follow the stable C headers, and the library is never closed.
                unsafe {
                    let handle = files.iter().map(|file| libc::dlopen(file.as_ptr(), libc::RTLD_NOW)).find(|h| !h.is_null())?;
                    Some(Self {
                        $($name: {
                            let symbol = libc::dlsym(handle, concat!(stringify!($name), "\0").as_ptr().cast());
                            if symbol.is_null() {
                                return None;
                            }
                            std::mem::transmute::<*mut c_void, unsafe extern "C" fn($($kind),*) $(-> $result)?>(symbol)
                        },)*
                    })
                }
            }
        }
    };
}

library! {
    /// Core drawing, windows and keyboard.
    X11 {
        XOpenDisplay(*const c_char) -> Dpy;
        XCloseDisplay(Dpy) -> c_int;
        XSetErrorHandler(extern "C" fn(Dpy, Ptr) -> c_int) -> Ptr;
        XDefaultScreen(Dpy) -> c_int;
        XRootWindow(Dpy, c_int) -> Window;
        XDefaultColormap(Dpy, c_int) -> c_ulong;
        XDefaultVisual(Dpy, c_int) -> Ptr;
        XDefaultDepth(Dpy, c_int) -> c_int;
        XInternAtom(Dpy, *const c_char, c_int) -> c_ulong;
        XAllocColor(Dpy, c_ulong, *mut XColor) -> c_int;
        XCreateSimpleWindow(Dpy, Window, c_int, c_int, c_uint, c_uint, c_uint, c_ulong, c_ulong) -> Window;
        XChangeWindowAttributes(Dpy, Window, c_ulong, *mut Attributes) -> c_int;
        XStoreName(Dpy, Window, *const c_char) -> c_int;
        XChangeProperty(Dpy, Window, c_ulong, c_ulong, c_int, c_int, *const c_ulong, c_int) -> c_int;
        XGetWindowProperty(Dpy, Window, c_ulong, c_long, c_long, c_int, c_ulong, *mut c_ulong, *mut c_int, *mut c_ulong, *mut c_ulong, *mut *mut c_ulong) -> c_int;
        XGetSelectionOwner(Dpy, c_ulong) -> Window;
        XGetInputFocus(Dpy, *mut Window, *mut c_int) -> c_int;
        XQueryTree(Dpy, Window, *mut Window, *mut Window, *mut *mut Window, *mut c_uint) -> c_int;
        XReparentWindow(Dpy, Window, Window, c_int, c_int) -> c_int;
        XMoveResizeWindow(Dpy, Window, c_int, c_int, c_uint, c_uint) -> c_int;
        XMapWindow(Dpy, Window) -> c_int;
        XUnmapWindow(Dpy, Window) -> c_int;
        XRaiseWindow(Dpy, Window) -> c_int;
        XClearWindow(Dpy, Window) -> c_int;
        XDestroyWindow(Dpy, Window) -> c_int;
        XSetWindowBackground(Dpy, Window, c_ulong) -> c_int;
        XSetWindowBackgroundPixmap(Dpy, Window, c_ulong) -> c_int;
        XCreatePixmap(Dpy, Window, c_uint, c_uint, c_uint) -> c_ulong;
        XFreePixmap(Dpy, c_ulong) -> c_int;
        XCreateBitmapFromData(Dpy, Window, *const u8, c_uint, c_uint) -> c_ulong;
        XCreateGC(Dpy, Window, c_ulong, Ptr) -> Ptr;
        XSetForeground(Dpy, Ptr, c_ulong) -> c_int;
        XFillRectangle(Dpy, Window, Ptr, c_int, c_int, c_uint, c_uint) -> c_int;
        XFillArc(Dpy, Window, Ptr, c_int, c_int, c_uint, c_uint, c_int, c_int) -> c_int;
        XGetImage(Dpy, Window, c_int, c_int, c_uint, c_uint, c_ulong, c_int) -> Ptr;
        XGetPixel(Ptr, c_int, c_int) -> c_ulong;
        XDestroyImage(Ptr) -> c_int;
        XFree(Ptr) -> c_int;
        XFlush(Dpy) -> c_int;
        XPending(Dpy) -> c_int;
        XNextEvent(Dpy, *mut Event) -> c_int;
        XStringToKeysym(*const c_char) -> c_ulong;
        XKeysymToKeycode(Dpy, c_ulong) -> u8;
        XKeysymToString(c_ulong) -> *const c_char;
        XLookupString(*mut KeyEvent, *mut c_char, c_int, *mut c_ulong, Ptr) -> c_int;
        XGrabKey(Dpy, c_int, c_uint, Window, c_int, c_int, c_int) -> c_int;
        XUngrabKey(Dpy, c_int, c_uint, Window) -> c_int;
        XGrabKeyboard(Dpy, Window, c_int, c_int, c_int, c_ulong) -> c_int;
        XUngrabKeyboard(Dpy, c_ulong) -> c_int;
        XGrabButton(Dpy, c_uint, c_uint, Window, c_int, c_uint, c_int, c_int, Window, c_ulong) -> c_int;
        XUngrabButton(Dpy, c_uint, c_uint, Window) -> c_int;
    }
}

library! {
    /// Text.
    Xft {
        XftFontOpenName(Dpy, c_int, *const c_char) -> *mut Font;
        XftColorAllocValue(Dpy, Ptr, c_ulong, *const RenderColor, *mut XftColor) -> c_int;
        XftTextExtentsUtf8(Dpy, *mut Font, *const u8, c_int, *mut GlyphInfo);
        XftDrawCreate(Dpy, Window, Ptr, c_ulong) -> Ptr;
        XftDrawStringUtf8(Ptr, *const XftColor, *mut Font, c_int, c_int, *const u8, c_int);
        XftDrawDestroy(Ptr);
    }
}

library! {
    /// Window shapes.
    Xext {
        XShapeCombineMask(Dpy, Window, c_int, c_int, c_int, c_ulong, c_int);
    }
}

library! {
    /// Monitor layout.
    Xinerama {
        XineramaIsActive(Dpy) -> c_int;
        XineramaQueryScreens(Dpy, *mut c_int) -> *mut Screen;
    }
}

#[repr(C)]
#[derive(Default)]
pub struct XColor {
    pub pixel: c_ulong,
    pub red: u16,
    pub green: u16,
    pub blue: u16,
    pub flags: c_char,
    pub pad: c_char,
}

/// XSetWindowAttributes.
#[repr(C)]
#[derive(Default)]
pub struct Attributes {
    pub background_pixmap: c_ulong,
    pub background_pixel: c_ulong,
    pub border_pixmap: c_ulong,
    pub border_pixel: c_ulong,
    pub bit_gravity: c_int,
    pub win_gravity: c_int,
    pub backing_store: c_int,
    pub backing_planes: c_ulong,
    pub backing_pixel: c_ulong,
    pub save_under: c_int,
    pub event_mask: c_long,
    pub do_not_propagate_mask: c_long,
    pub override_redirect: c_int,
    pub colormap: c_ulong,
    pub cursor: c_ulong,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct RenderColor {
    pub red: u16,
    pub green: u16,
    pub blue: u16,
    pub alpha: u16,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct XftColor {
    pub pixel: c_ulong,
    pub color: RenderColor,
}

/// Start of XftFont; the library owns the rest.
#[repr(C)]
pub struct Font {
    pub ascent: c_int,
    pub descent: c_int,
    pub height: c_int,
}

#[repr(C)]
#[derive(Default)]
pub struct GlyphInfo {
    pub width: u16,
    pub height: u16,
    pub x: i16,
    pub y: i16,
    pub x_advance: i16,
    pub y_advance: i16,
}

/// XineramaScreenInfo.
#[repr(C)]
pub struct Screen {
    pub number: c_int,
    pub x: i16,
    pub y: i16,
    pub width: i16,
    pub height: i16,
}

/// XKeyEvent; a button event has the same layout with the button as its code.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct KeyEvent {
    pub kind: c_int,
    pub serial: c_ulong,
    pub sent: c_int,
    pub display: Dpy,
    pub window: Window,
    pub root: Window,
    pub child: Window,
    pub time: c_ulong,
    pub x: c_int,
    pub y: c_int,
    pub root_x: c_int,
    pub root_y: c_int,
    pub state: c_uint,
    pub code: c_uint,
    pub same_screen: c_int,
}

/// XEvent.
#[repr(C)]
pub union Event {
    pub kind: c_int,
    pub key: KeyEvent,
    pub pad: [c_long; 24],
}
