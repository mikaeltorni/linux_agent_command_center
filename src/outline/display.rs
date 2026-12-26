//! Draws strips, labels and glyphs on one X11 display.

use super::glow::{self, Rgb};
use super::label::BACKGROUND;
use super::layout::{Area, EDGES};
use super::xlib::{
    Attributes, Dpy, Event, Font, GlyphInfo, KeyEvent, RenderColor, Window, X11, XColor, Xext, Xft, XftColor, Xinerama,
};
use std::cell::{Cell, RefCell};
use std::collections::HashMap;
use std::ffi::{CStr, c_int, c_uint, c_ulong, c_void};
use std::ptr::{null, null_mut};
use std::time::{Duration, Instant};

const FONTS: [&CStr; 3] = [c"DejaVu Sans Mono:bold:size=10", c"Monospace:bold:size=10", c"sans:bold:size=10"];
const TEXT_CACHE: usize = 4096;
const MONITORS_FOR: Duration = Duration::from_secs(2);
const MANAGER_FOR: Duration = Duration::from_millis(20);
/// Bright pixels of a glyph; dark ones let the title bar show through.
const INK: c_ulong = 64;
const OVERRIDE_REDIRECT: c_ulong = 1 << 9;
const REPLACE: c_int = 0;
const ANY_MODIFIER: c_uint = 1 << 15;
const BUTTON_PRESS: c_uint = 1 << 2;
const CARDINAL: c_ulong = 6;
const ATOM: c_ulong = 4;

/// Size of a text.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Extent {
    pub width: i32,
    pub height: i32,
    pub ascent: i32,
}

/// Window drawn by Xft; ends its drawing state when dropped by `Display::destroy`.
#[derive(Clone, Copy)]
pub struct Canvas(*mut c_void);

/// Key or button event for the helper.
#[derive(Debug, PartialEq)]
pub enum Input {
    Click(Window),
    /// Window, modifier bits, key name such as `Ctrl+a`, and typed text.
    Key { window: Window, state: u32, name: String, text: String },
}

/// Connection used for all drawing.
pub struct Display {
    x: X11,
    xft: Option<Xft>,
    xext: Option<Xext>,
    xinerama: Option<Xinerama>,
    dpy: Dpy,
    screen: c_int,
    root: Window,
    colormap: c_ulong,
    visual: *mut c_void,
    gc: *mut c_void,
    font: *mut Font,
    state: c_ulong,
    skip: [c_ulong; 2],
    opacity: c_ulong,
    pixels: RefCell<HashMap<Rgb, c_ulong>>,
    colors: RefCell<HashMap<Rgb, XftColor>>,
    extents: RefCell<HashMap<String, Extent>>,
    monitors: RefCell<Option<(Instant, Vec<Area>)>>,
    manager: Cell<Option<(Instant, bool)>>,
}

/// Ignore errors about windows that closed meanwhile.
///
/// Parameters: _display - connection; _event - error.
/// Returns: 0.
extern "C" fn ignore(_display: Dpy, _event: *mut c_void) -> c_int {
    0
}

impl Display {
    /// Connect to the display of the environment.
    ///
    /// Parameters: none.
    /// Returns: the display, or why it cannot be used.
    pub fn open() -> Result<Self, String> {
        let x = X11::load(&[c"libX11.so.6"]).ok_or("libX11 is not installed")?;
        let xft = Xft::load(&[c"libXft.so.2"]);
        // SAFETY: every call below follows the Xlib rules for a connection checked to be open.
        unsafe {
            let dpy = (x.XOpenDisplay)(null());
            if dpy.is_null() {
                return Err("cannot open the X11 display".into());
            }
            (x.XSetErrorHandler)(ignore);
            let screen = (x.XDefaultScreen)(dpy);
            let root = (x.XRootWindow)(dpy, screen);
            let atom = |name: &CStr| (x.XInternAtom)(dpy, name.as_ptr(), 0);
            let open = |xft: &Xft| FONTS.iter().map(|name| (xft.XftFontOpenName)(dpy, screen, name.as_ptr())).find(|font| !font.is_null());
            let font = xft.as_ref().and_then(open).unwrap_or(null_mut());
            if font.is_null() {
                eprintln!("WARNING no text font; labels are off");
            }
            Ok(Self {
                state: atom(c"_NET_WM_STATE"),
                skip: [atom(c"_NET_WM_STATE_SKIP_TASKBAR"), atom(c"_NET_WM_STATE_SKIP_PAGER")],
                opacity: atom(c"_NET_WM_WINDOW_OPACITY"),
                colormap: (x.XDefaultColormap)(dpy, screen),
                visual: (x.XDefaultVisual)(dpy, screen),
                gc: (x.XCreateGC)(dpy, root, 0, null_mut()),
                xext: Xext::load(&[c"libXext.so.6"]),
                xinerama: Xinerama::load(&[c"libXinerama.so.1"]),
                pixels: RefCell::default(),
                colors: RefCell::default(),
                extents: RefCell::default(),
                monitors: RefCell::default(),
                manager: Cell::default(),
                x, xft, dpy, screen, root, font,
            })
        }
    }

    /// Find the pixel value of a color.
    ///
    /// Parameters: self - display; color - color.
    /// Returns: the pixel value.
    fn pixel(&self, color: Rgb) -> c_ulong {
        *self.pixels.borrow_mut().entry(color).or_insert_with(|| {
            let [red, green, blue] = color.map(|part| u16::from(part) * 257);
            let mut request = XColor { red, green, blue, flags: 7, ..XColor::default() };
            // SAFETY: the request outlives the call.
            let known = unsafe { (self.x.XAllocColor)(self.dpy, self.colormap, &mut request) } != 0;
            if known { request.pixel } else { c_ulong::from(u32::from_be_bytes([0, color[0], color[1], color[2]])) }
        })
    }

    /// Find the text color.
    ///
    /// Parameters: self - display; color - color.
    /// Returns: the Xft color, or nothing without Xft.
    fn ink(&self, color: Rgb) -> Option<XftColor> {
        if let Some(known) = self.colors.borrow().get(&color) {
            return Some(*known);
        }
        let xft = self.xft.as_ref()?;
        let [red, green, blue] = color.map(|part| u16::from(part) * 257);
        let mut result = XftColor::default();
        let request = RenderColor { red, green, blue, alpha: u16::MAX };
        // SAFETY: both structures outlive the call.
        let known = unsafe { (xft.XftColorAllocValue)(self.dpy, self.visual, self.colormap, &request, &mut result) } != 0;
        known.then(|| {
            self.colors.borrow_mut().insert(color, result);
            result
        })
    }

    /// Measure a text.
    ///
    /// Parameters: self - display; text - one line.
    /// Returns: its size, or nothing without a font.
    pub fn extent(&self, text: &str) -> Option<Extent> {
        if let Some(known) = self.extents.borrow().get(text) {
            return Some(*known);
        }
        let xft = self.xft.as_ref().filter(|_| !self.font.is_null())?;
        let mut info = GlyphInfo::default();
        // SAFETY: the font stays open with the display; the text length is given in bytes.
        let result = unsafe {
            (xft.XftTextExtentsUtf8)(self.dpy, self.font, text.as_ptr(), text.len() as c_int, &mut info);
            let width = if info.x_advance != 0 { i32::from(info.x_advance) } else { i32::from(info.width) };
            Extent { width, height: (*self.font).height, ascent: (*self.font).ascent }
        };
        let mut cache = self.extents.borrow_mut();
        if cache.len() >= TEXT_CACHE {
            cache.clear();
        }
        cache.insert(text.to_string(), result);
        Some(result)
    }

    /// Create an unmanaged window that task bars ignore.
    ///
    /// Parameters: self - display; name - window title; color - background; opacity - strength, if not solid.
    /// Returns: the hidden window.
    pub fn create(&self, name: &CStr, color: Rgb, opacity: Option<f64>) -> Window {
        // SAFETY: the attributes outlive the call, and only the flagged field is read.
        unsafe {
            let window = (self.x.XCreateSimpleWindow)(self.dpy, self.root, 0, 0, 1, 1, 0, 0, self.pixel(color));
            let mut wanted = Attributes { override_redirect: 1, ..Attributes::default() };
            (self.x.XChangeWindowAttributes)(self.dpy, window, OVERRIDE_REDIRECT, &mut wanted);
            (self.x.XStoreName)(self.dpy, window, name.as_ptr());
            self.hints(window, opacity);
            window
        }
    }

    /// Set the task bar and opacity hints.
    ///
    /// Parameters: self - display; window - own window; opacity - strength, if not solid.
    /// Returns: None.
    fn hints(&self, window: Window, opacity: Option<f64>) {
        // SAFETY: the arrays outlive the calls and hold the stated number of items.
        unsafe {
            (self.x.XChangeProperty)(self.dpy, window, self.state, ATOM, 32, REPLACE, self.skip.as_ptr(), 2);
            if let Some(opacity) = opacity {
                let value = (opacity.clamp(0.2, 1.0) * f64::from(u32::MAX)).round_ties_even() as c_ulong;
                (self.x.XChangeProperty)(self.dpy, window, self.opacity, CARDINAL, 32, REPLACE, &value, 1);
            }
        }
    }

    /// Read the parent of a window.
    ///
    /// Parameters: self - display; window - window.
    /// Returns: the parent, or nothing when the window is gone.
    fn parent(&self, window: Window) -> Option<Window> {
        let (mut root, mut parent, mut children, mut count) = (0, 0, null_mut(), 0);
        // SAFETY: the list belongs to the caller and is freed once.
        unsafe {
            let known = (self.x.XQueryTree)(self.dpy, window, &mut root, &mut parent, &mut children, &mut count);
            if !children.is_null() {
                (self.x.XFree)(children.cast());
            }
            (known != 0).then_some(parent)
        }
    }

    /// Tell whether a window still exists.
    ///
    /// Parameters: self - display; window - own window; siblings - children read in this tick.
    /// Returns: true when it exists.
    pub fn exists(&self, window: Window, siblings: &[u32]) -> bool {
        window != 0 && (siblings.iter().any(|child| Window::from(*child) == window) || self.parent(window).is_some())
    }

    /// Move a window, paint its background and show it on top.
    ///
    /// Parameters: self - display; window - own window; area - position in its parent and size;
    /// parent - terminal frame, or the desktop; color - background; opacity - strength;
    /// pixmap - finished picture that replaces the background, freed here.
    /// Returns: None.
    pub fn place(&self, window: Window, area: Area, parent: Option<Window>, color: Rgb, opacity: f64, pixmap: Option<c_ulong>) {
        let target = parent.unwrap_or(self.root);
        // SAFETY: the windows may be gone; the error handler then ignores the request.
        unsafe {
            if self.parent(window) != Some(target) {
                (self.x.XReparentWindow)(self.dpy, window, target, area.x, area.y);
            }
            match pixmap {
                Some(pixmap) => {
                    (self.x.XSetWindowBackgroundPixmap)(self.dpy, window, pixmap);
                    (self.x.XFreePixmap)(self.dpy, pixmap);
                }
                None => drop((self.x.XSetWindowBackground)(self.dpy, window, self.pixel(color))),
            }
            let (width, height) = (area.width.max(1) as c_uint, area.height.max(1) as c_uint);
            (self.x.XMoveResizeWindow)(self.dpy, window, area.x, area.y, width, height);
            self.hints(window, Some(opacity));
            (self.x.XClearWindow)(self.dpy, window);
            (self.x.XMapWindow)(self.dpy, window);
            (self.x.XRaiseWindow)(self.dpy, window);
        }
    }

    /// Change the color of a shown strip.
    ///
    /// Parameters: self - display; window - strip; color - background; opacity - strength.
    /// Returns: None.
    pub fn repaint(&self, window: Window, color: Rgb, opacity: f64) {
        // SAFETY: plain requests on an own window.
        unsafe {
            (self.x.XSetWindowBackground)(self.dpy, window, self.pixel(color));
            (self.x.XClearWindow)(self.dpy, window);
        }
        self.hints(window, Some(opacity));
    }

    /// Fill rectangles.
    ///
    /// Parameters: self - display; drawable - window or picture; pieces - areas and colors.
    /// Returns: None.
    pub fn fill(&self, drawable: Window, pieces: &[(Area, Rgb)]) {
        for (area, color) in pieces {
            let (width, height) = (area.width.max(0) as c_uint, area.height.max(0) as c_uint);
            // SAFETY: the graphics context lives as long as the display.
            unsafe {
                (self.x.XSetForeground)(self.dpy, self.gc, self.pixel(*color));
                (self.x.XFillRectangle)(self.dpy, drawable, self.gc, area.x, area.y, width, height);
            }
        }
    }

    /// Draw a frame along the inner edge.
    ///
    /// Parameters: self - display; window - label; width, height - its size; color - color; thickness - line width.
    /// Returns: None.
    pub fn outline(&self, window: Window, width: i32, height: i32, color: Rgb, thickness: i32) {
        let line = |x, y, width, height| (Area { x, y, width, height }, color);
        let t = thickness;
        let lines = [line(0, 0, width, t), line(0, height - t, width, t), line(0, 0, t, height), line(width - t, 0, t, height)];
        self.fill(window, &lines);
    }

    /// Paint a glowing border strip.
    ///
    /// Parameters: self - display; window - strip; edge - index in `EDGES`; area - its size; strength - glow.
    /// Returns: None.
    pub fn glow(&self, window: Window, edge: usize, area: Area, strength: f64) {
        let across = edge < 2;
        let thickness = if across { area.height } else { area.width };
        let rows: Vec<(Area, Rgb)> = (0..)
            .zip(glow::profile(strength, thickness.max(1) as u32))
            .map(|(depth, color)| {
                let at = if ["bottom", "right"].contains(&EDGES[edge]) { thickness - 1 - depth } else { depth };
                let row = if across {
                    Area { x: 0, y: at, width: area.width, height: 1 }
                } else {
                    Area { x: at, y: 0, width: 1, height: area.height }
                };
                (row, color)
            })
            .collect();
        self.fill(window, &rows);
    }

    /// Paint the three typing dots.
    ///
    /// Parameters: self - display; window - label; width, height - its size; dots - lift and brightness.
    /// Returns: None.
    pub fn dots(&self, window: Window, width: i32, height: i32, dots: &[(f64, f64); 3]) {
        self.fill(window, &[(Area { x: 0, y: 0, width, height }, BACKGROUND)]);
        let left = ((width - 18) / 2).max(2);
        let base = ((height - 4) / 2 + 2).max(4);
        for (at, (lift, brightness)) in (0..).zip(dots) {
            let channel = (248.0 * brightness).round_ties_even() as u8;
            let color = [channel, channel.saturating_add(2), channel.saturating_add(6)];
            let top = (base - (4.0 * lift).round_ties_even() as i32).max(1);
            // SAFETY: the graphics context lives as long as the display.
            unsafe {
                (self.x.XSetForeground)(self.dpy, self.gc, self.pixel(color));
                (self.x.XFillArc)(self.dpy, window, self.gc, left + at * 7, top, 4, 4, 0, 360 * 64);
            }
        }
    }

    /// Create a picture to paint before it is shown.
    ///
    /// Parameters: self - display; width, height - size.
    /// Returns: the picture, filled with the label background.
    pub fn picture(&self, width: i32, height: i32) -> c_ulong {
        // SAFETY: the size is at least one pixel.
        let pixmap = unsafe {
            let depth = (self.x.XDefaultDepth)(self.dpy, self.screen) as c_uint;
            (self.x.XCreatePixmap)(self.dpy, self.root, width.max(1) as c_uint, height.max(1) as c_uint, depth)
        };
        self.fill(pixmap, &[(Area { x: 0, y: 0, width, height }, BACKGROUND)]);
        pixmap
    }

    /// Prepare a window or picture for text.
    ///
    /// Parameters: self - display; drawable - window or picture.
    /// Returns: the canvas, or nothing without a font.
    pub fn canvas(&self, drawable: Window) -> Option<Canvas> {
        let xft = self.xft.as_ref().filter(|_| !self.font.is_null())?;
        // SAFETY: the drawable was just created or is checked by the caller.
        let draw = unsafe { (xft.XftDrawCreate)(self.dpy, drawable, self.visual, self.colormap) };
        (!draw.is_null()).then_some(Canvas(draw))
    }

    /// End text drawing.
    ///
    /// Parameters: self - display; canvas - canvas that is not used again.
    /// Returns: None.
    pub fn end(&self, canvas: Canvas) {
        if let Some(xft) = &self.xft {
            // SAFETY: callers give up the canvas here.
            unsafe { (xft.XftDrawDestroy)(canvas.0) };
        }
    }

    /// Draw a text.
    ///
    /// Parameters: self - display; canvas - target; x, baseline - position; text - one line; color - color.
    /// Returns: None.
    pub fn text(&self, canvas: Canvas, x: i32, baseline: i32, text: &str, color: Rgb) {
        if let (Some(xft), Some(ink)) = (&self.xft, self.ink(color)) {
            // SAFETY: canvas and font are open; the length is given in bytes.
            unsafe { (xft.XftDrawStringUtf8)(canvas.0, &ink, self.font, x, baseline, text.as_ptr(), text.len() as c_int) };
        }
    }

    /// Show a text whose window has the shape of its letters.
    ///
    /// Parameters: self - display; window - glyph window; area - position in its parent and size;
    /// parent - terminal frame, or the desktop; text - text; ascent - baseline.
    /// Returns: true when it is shown.
    pub fn glyph(&self, window: Window, area: Area, parent: Option<Window>, text: &str, ascent: i32) -> bool {
        let Some(xext) = &self.xext else { return false };
        let (width, height) = (area.width.max(1), area.height.max(1));
        // SAFETY: image and pictures are checked, used within their size and freed once.
        unsafe {
            let pixmap = self.picture(width, height);
            self.fill(pixmap, &[(Area { x: 0, y: 0, width, height }, [0; 3])]);
            if let Some(canvas) = self.canvas(pixmap) {
                self.text(canvas, 0, ascent, text, [255; 3]);
                self.end(canvas);
            }
            let image = (self.x.XGetImage)(self.dpy, pixmap, 0, 0, width as c_uint, height as c_uint, c_ulong::from(u32::MAX), 2);
            if image.is_null() {
                (self.x.XFreePixmap)(self.dpy, pixmap);
                return false;
            }
            let stride = (width as usize).div_ceil(8);
            let mut bits = vec![0u8; stride * height as usize];
            for y in 0..height {
                for x in 0..width {
                    let pixel = (self.x.XGetPixel)(image, x, y);
                    if [16, 8, 0].iter().any(|shift| pixel >> shift & 255 > INK) {
                        bits[y as usize * stride + x as usize / 8] |= 1 << (x % 8);
                    }
                }
            }
            (self.x.XDestroyImage)(image);
            let visible = bits.iter().any(|byte| *byte != 0);
            if visible {
                let mask = (self.x.XCreateBitmapFromData)(self.dpy, window, bits.as_ptr(), width as c_uint, height as c_uint);
                (xext.XShapeCombineMask)(self.dpy, window, 0, 0, 0, mask, 0);
                (self.x.XFreePixmap)(self.dpy, mask);
                if let Some(parent) = parent {
                    (self.x.XReparentWindow)(self.dpy, window, parent, area.x, area.y);
                }
                (self.x.XMoveResizeWindow)(self.dpy, window, area.x, area.y, width as c_uint, height as c_uint);
                (self.x.XSetWindowBackgroundPixmap)(self.dpy, window, pixmap);
                (self.x.XClearWindow)(self.dpy, window);
                (self.x.XMapWindow)(self.dpy, window);
                (self.x.XRaiseWindow)(self.dpy, window);
            }
            (self.x.XFreePixmap)(self.dpy, pixmap);
            visible
        }
    }

    /// Hide a window.
    ///
    /// Parameters: self - display; window - own window.
    /// Returns: None.
    pub fn hide(&self, window: Window) {
        // SAFETY: plain request on an own window.
        unsafe { (self.x.XUnmapWindow)(self.dpy, window) };
    }

    /// Remove a window.
    ///
    /// Parameters: self - display; window - own window that is not used again.
    /// Returns: None.
    pub fn destroy(&self, window: Window) {
        // SAFETY: plain request on an own window.
        unsafe { (self.x.XDestroyWindow)(self.dpy, window) };
    }

    /// Send all waiting requests.
    ///
    /// Parameters: self - display.
    /// Returns: None.
    pub fn flush(&self) {
        // SAFETY: the connection is open.
        unsafe { (self.x.XFlush)(self.dpy) };
    }

    /// Receive or release clicks on a label.
    ///
    /// Parameters: self - display; window - label; wanted - receive them.
    /// Returns: None.
    pub fn grab_clicks(&self, window: Window, wanted: bool) {
        // SAFETY: plain requests on an own window.
        unsafe {
            if wanted {
                (self.x.XGrabButton)(self.dpy, 1, ANY_MODIFIER, window, 0, BUTTON_PRESS, 1, 1, 0, 0);
            } else {
                (self.x.XUngrabButton)(self.dpy, 1, ANY_MODIFIER, window);
            }
        }
    }

    /// Find the code of a named key.
    ///
    /// Parameters: self - display; name - key name.
    /// Returns: the code, 0 when the keyboard lacks it.
    pub fn key_code(&self, name: &CStr) -> i32 {
        // SAFETY: the name ends with a zero byte.
        unsafe { (self.x.XKeysymToKeycode)(self.dpy, (self.x.XStringToKeysym)(name.as_ptr())).into() }
    }

    /// Receive a key pressed in a terminal.
    ///
    /// Parameters: self - display; window - terminal; code - key; modifiers - exact modifier sets;
    /// an empty list releases the key.
    /// Returns: None.
    pub fn grab_key(&self, window: Window, code: i32, modifiers: &[u32]) {
        // SAFETY: plain requests; a closed window is ignored by the error handler.
        unsafe {
            if modifiers.is_empty() {
                (self.x.XUngrabKey)(self.dpy, code, ANY_MODIFIER, window);
            }
            for bits in modifiers {
                (self.x.XGrabKey)(self.dpy, code, *bits, window, 0, 1, 1);
            }
        }
    }

    /// Receive all keys while a title is edited.
    ///
    /// Parameters: self - display; window - terminal, or nothing to release the keyboard.
    /// Returns: true when the request was granted.
    pub fn grab_keyboard(&self, window: Option<Window>) -> bool {
        // SAFETY: plain requests on the open connection.
        unsafe {
            match window {
                Some(window) => (self.x.XGrabKeyboard)(self.dpy, window, 0, 1, 1, 0) == 0,
                None => (self.x.XUngrabKeyboard)(self.dpy, 0) != 0,
            }
        }
    }

    /// Take the waiting clicks and keys.
    ///
    /// Parameters: self - display.
    /// Returns: the events in order.
    pub fn inputs(&self) -> Vec<Input> {
        let mut result = Vec::new();
        // SAFETY: Xlib fills the whole union, and the kind tells which part is valid.
        unsafe {
            while (self.x.XPending)(self.dpy) > 0 {
                let mut event = Event { pad: [0; 24] };
                (self.x.XNextEvent)(self.dpy, &mut event);
                match event.kind {
                    2 => result.push(self.key(event.key)),
                    4 if event.key.code == 1 => result.push(Input::Click(event.key.window)),
                    _ => {}
                }
            }
        }
        result
    }

    /// Read a key event.
    ///
    /// Parameters: self - display; event - key event.
    /// Returns: the key with its name and text.
    fn key(&self, mut event: KeyEvent) -> Input {
        let (mut buffer, mut symbol) = ([0; 64], 0);
        // SAFETY: the buffer size is passed on, and the returned name is static.
        let (typed, name) = unsafe {
            let size = (self.x.XLookupString)(&mut event, buffer.as_mut_ptr(), 63, &mut symbol, null_mut());
            let name = (self.x.XKeysymToString)(symbol);
            let name = if name.is_null() { "" } else { CStr::from_ptr(name).to_str().unwrap_or("") };
            (buffer[..size.clamp(0, 63) as usize].iter().map(|byte| *byte as u8).collect::<Vec<u8>>(), name)
        };
        let text = match symbol as u32 {
            // Keys outside Latin-1 carry their Unicode number.
            unicode @ 0x0100_0000..=0x0110_ffff => char::from_u32(unicode - 0x0100_0000).map(String::from).unwrap_or_default(),
            latin @ 160..=255 => char::from_u32(latin).map(String::from).unwrap_or_default(),
            _ => String::from_utf8_lossy(&typed).into_owned(),
        };
        let printable = !text.is_empty() && !text.chars().any(char::is_control);
        let held = [(4, "Ctrl"), (8, "Alt"), (1, "Shift")];
        let held = held.iter().filter(|(bit, name)| event.state & bit != 0 && !(*name == "Shift" && printable));
        let prefix: String = held.map(|(_, name)| format!("{name}+")).collect();
        let name = if prefix.is_empty() { name.to_string() } else { prefix + &name.to_lowercase() };
        Input::Key { window: event.window, state: event.state, name, text }
    }

    /// Read the monitors, at most every two seconds.
    ///
    /// Parameters: self - display.
    /// Returns: their areas, none when unknown.
    pub fn monitors(&self) -> Vec<Area> {
        if let Some((read, areas)) = &*self.monitors.borrow() {
            if read.elapsed() < MONITORS_FOR {
                return areas.clone();
            }
        }
        let areas = self.xinerama.as_ref().map_or_else(Vec::new, |xinerama| {
            // SAFETY: the list holds `count` screens and is freed once.
            unsafe {
                let mut count = 0;
                if (xinerama.XineramaIsActive)(self.dpy) == 0 {
                    return Vec::new();
                }
                let screens = (xinerama.XineramaQueryScreens)(self.dpy, &mut count);
                if screens.is_null() {
                    return Vec::new();
                }
                let list = std::slice::from_raw_parts(screens, count.max(0) as usize);
                let area = |s: &super::xlib::Screen| Area { x: s.x.into(), y: s.y.into(), width: s.width.into(), height: s.height.into() };
                let areas = list.iter().map(area).collect();
                (self.x.XFree)(screens.cast());
                areas
            }
        });
        *self.monitors.borrow_mut() = Some((Instant::now(), areas.clone()));
        areas
    }

    /// Find the window with the keyboard focus.
    ///
    /// Parameters: self - display.
    /// Returns: the window, or nothing when the desktop has the focus.
    pub fn focused(&self) -> Option<Window> {
        let (mut window, mut revert) = (0, 0);
        // SAFETY: both values outlive the call.
        unsafe { (self.x.XGetInputFocus)(self.dpy, &mut window, &mut revert) };
        (window > 1 && window != self.root).then_some(window)
    }

    /// Read one number that the window manager keeps on the desktop.
    ///
    /// Parameters: self - display; name - property name.
    /// Returns: the number, or nothing when it is not set.
    fn root_number(&self, name: &CStr) -> Option<c_ulong> {
        let (mut kind, mut format, mut count, mut rest, mut value) = (0, 0, 0, 0, null_mut());
        // SAFETY: the value belongs to the caller, is read only when present and freed once.
        unsafe {
            let atom = (self.x.XInternAtom)(self.dpy, name.as_ptr(), 0);
            let status = (self.x.XGetWindowProperty)(
                self.dpy, self.root, atom, 0, 1, 0, 0, &mut kind, &mut format, &mut count, &mut rest, &mut value,
            );
            let number = (status == 0 && count > 0 && !value.is_null()).then(|| *value);
            if !value.is_null() {
                (self.x.XFree)(value.cast());
            }
            number
        }
    }

    /// Read the shown workspace.
    ///
    /// Parameters: self - display.
    /// Returns: its number from 0, or nothing when unknown.
    pub fn desktop(&self) -> Option<u32> {
        self.root_number(c"_NET_CURRENT_DESKTOP").map(|number| number as u32)
    }

    /// Tell whether the window manager runs and lists its windows.
    ///
    /// Parameters: self - display.
    /// Returns: false while GNOME Shell restarts.
    pub fn manager_ready(&self) -> bool {
        if let Some((read, ready)) = self.manager.get().filter(|(read, _)| read.elapsed() < MANAGER_FOR) {
            let _ = read;
            return ready;
        }
        let name = std::ffi::CString::new(format!("WM_S{}", self.screen)).unwrap_or_default();
        // SAFETY: the name ends with a zero byte.
        let owned = unsafe { (self.x.XGetSelectionOwner)(self.dpy, (self.x.XInternAtom)(self.dpy, name.as_ptr(), 0)) } != 0;
        let ready = owned && self.root_number(c"_NET_CLIENT_LIST").is_some();
        self.manager.set(Some((Instant::now(), ready)));
        ready
    }
}

impl Drop for Display {
    /// Close the connection, which removes all own windows.
    ///
    /// Parameters: self - display.
    /// Returns: None.
    fn drop(&mut self) {
        // SAFETY: nothing uses the connection afterwards.
        unsafe { (self.x.XCloseDisplay)(self.dpy) };
    }
}
