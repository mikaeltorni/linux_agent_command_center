//! Reads and writes pictures with the desktop's GdkPixbuf library.
//!
//! The library is opened when first needed, so programs start without it and
//! building needs no extra system packages.

use std::ffi::{CStr, CString, c_char, c_int, c_uint, c_void};
use std::os::unix::ffi::OsStrExt;
use std::path::Path;
use std::ptr::{null, null_mut};
use std::sync::OnceLock;

/// Picture with four bytes per pixel: red, green, blue, alpha.
pub struct Picture {
    pub width: usize,
    pub height: usize,
    pub pixels: Vec<u8>,
}

#[repr(C)]
struct GError {
    domain: u32,
    code: c_int,
    message: *const c_char,
}

#[repr(C)]
struct GSList {
    data: *mut c_void,
    next: *mut GSList,
}

type Pixbuf = *mut c_void;
type Load = unsafe extern "C" fn(*const c_char, c_int, c_int, c_int, *mut *mut GError) -> Pixbuf;
type AddAlpha = unsafe extern "C" fn(Pixbuf, c_int, u8, u8, u8) -> Pixbuf;
type Wrap = unsafe extern "C" fn(
    *const u8, c_int, c_int, c_int, c_int, c_int, c_int, *const c_void, *const c_void,
) -> Pixbuf;
type Save = unsafe extern "C" fn(
    Pixbuf, *const c_char, *const c_char, *const *const c_char, *const *const c_char, *mut *mut GError,
) -> c_int;

struct Library {
    load: Load,
    add_alpha: AddAlpha,
    wrap: Wrap,
    save: Save,
    width: unsafe extern "C" fn(Pixbuf) -> c_int,
    height: unsafe extern "C" fn(Pixbuf) -> c_int,
    stride: unsafe extern "C" fn(Pixbuf) -> c_int,
    bytes: unsafe extern "C" fn(Pixbuf, *mut c_uint) -> *const u8,
    release: unsafe extern "C" fn(*mut c_void),
    free_error: unsafe extern "C" fn(*mut GError),
    formats: unsafe extern "C" fn() -> *mut GSList,
    format_name: unsafe extern "C" fn(*mut c_void) -> *mut c_char,
    free_list: unsafe extern "C" fn(*mut GSList),
    free: unsafe extern "C" fn(*mut c_void),
}

/// Open the library once.
///
/// Parameters: none.
/// Returns: its functions, or nothing when it is not installed.
fn library() -> Option<&'static Library> {
    static LIBRARY: OnceLock<Option<Library>> = OnceLock::new();
    // SAFETY: the names and types match the stable GdkPixbuf 2.x and GLib 2.x interfaces,
    // and the libraries stay open for the life of the process.
    let open = || unsafe {
        let handle = libc::dlopen(c"libgdk_pixbuf-2.0.so.0".as_ptr(), libc::RTLD_NOW);
        if handle.is_null() {
            return None;
        }
        // Dependencies of the opened library, such as GLib, are searched too.
        macro_rules! function {
            ($name:literal) => {{
                let symbol = libc::dlsym(handle, $name.as_ptr());
                if symbol.is_null() {
                    return None;
                }
                std::mem::transmute(symbol)
            }};
        }
        Some(Library {
            load: function!(c"gdk_pixbuf_new_from_file_at_scale"),
            add_alpha: function!(c"gdk_pixbuf_add_alpha"),
            wrap: function!(c"gdk_pixbuf_new_from_data"),
            save: function!(c"gdk_pixbuf_savev"),
            width: function!(c"gdk_pixbuf_get_width"),
            height: function!(c"gdk_pixbuf_get_height"),
            stride: function!(c"gdk_pixbuf_get_rowstride"),
            bytes: function!(c"gdk_pixbuf_get_pixels_with_length"),
            release: function!(c"g_object_unref"),
            free_error: function!(c"g_error_free"),
            formats: function!(c"gdk_pixbuf_get_formats"),
            format_name: function!(c"gdk_pixbuf_format_get_name"),
            free_list: function!(c"g_slist_free"),
            free: function!(c"g_free"),
        })
    };
    LIBRARY.get_or_init(open).as_ref()
}

/// Tell whether vector icons can be read.
///
/// Parameters: none.
/// Returns: true when the SVG loader is installed.
pub fn reads_svg() -> bool {
    let Some(library) = library() else { return false };
    let mut found = false;
    // SAFETY: the list and each name belong to the caller; the format entries do not.
    unsafe {
        let formats = (library.formats)();
        let mut entry = formats;
        while !entry.is_null() {
            let name = (library.format_name)((*entry).data);
            found |= !name.is_null() && CStr::from_ptr(name) == c"svg";
            (library.free)(name.cast());
            entry = (*entry).next;
        }
        (library.free_list)(formats);
    }
    found
}

/// Take the message out of a library error.
///
/// Parameters: library - open library; error - its error, may be null.
/// Returns: the message.
fn message(library: &Library, error: *mut GError) -> String {
    if error.is_null() {
        return "unknown picture error".into();
    }
    // SAFETY: a set error holds a valid text and is freed exactly once here.
    unsafe {
        let text = CStr::from_ptr((*error).message).to_string_lossy().into_owned();
        (library.free_error)(error);
        text
    }
}

/// Prepare a path for the library.
///
/// Parameters: path - file.
/// Returns: its bytes with an end mark, or an error for an impossible name.
fn file_name(path: &Path) -> Result<CString, String> {
    CString::new(path.as_os_str().as_bytes()).map_err(|error| error.to_string())
}

/// Read a picture, scaled to fit a square with its proportions kept.
///
/// Parameters: path - PNG or SVG file; side - square size.
/// Returns: the picture, or why it cannot be read.
pub fn load(path: &Path, side: usize) -> Result<Picture, String> {
    let library = library().ok_or("GdkPixbuf is not installed")?;
    let name = file_name(path)?;
    let side = side as c_int;
    let mut error = null_mut();
    // SAFETY: every object is checked and released once; rows are copied before that,
    // within the length the library reports.
    unsafe {
        let source = (library.load)(name.as_ptr(), side, side, 1, &mut error);
        if source.is_null() {
            return Err(message(library, error));
        }
        let image = (library.add_alpha)(source, 0, 0, 0, 0);
        (library.release)(source);
        if image.is_null() {
            return Err("not enough memory for the picture".into());
        }
        let (width, height) = ((library.width)(image) as usize, (library.height)(image) as usize);
        let stride = (library.stride)(image) as usize;
        let mut length = 0;
        let bytes = (library.bytes)(image, &mut length);
        let content = std::slice::from_raw_parts(bytes, length as usize);
        let pixels = content.chunks(stride).take(height).flat_map(|row| &row[..width * 4]).copied().collect();
        (library.release)(image);
        Ok(Picture { width, height, pixels })
    }
}

/// Write a picture as PNG.
///
/// Parameters: picture - picture to write; path - file to create.
/// Returns: nothing, or why it cannot be written.
pub fn save(picture: &Picture, path: &Path) -> Result<(), String> {
    let library = library().ok_or("GdkPixbuf is not installed")?;
    let name = file_name(path)?;
    let (width, height) = (picture.width as c_int, picture.height as c_int);
    assert_eq!(picture.pixels.len(), picture.width * picture.height * 4);
    let mut error = null_mut();
    // SAFETY: the pixels outlive the wrapper, which only reads them and frees nothing.
    unsafe {
        let image = (library.wrap)(picture.pixels.as_ptr(), 0, 1, 8, width, height, width * 4, null(), null());
        if image.is_null() {
            return Err("not enough memory for the picture".into());
        }
        let saved = (library.save)(image, name.as_ptr(), c"png".as_ptr(), null(), null(), &mut error);
        (library.release)(image);
        if saved == 0 { Err(message(library, error)) } else { Ok(()) }
    }
}
