//! Wnck owns its windows, workspaces and list nodes. The helper loads its
//! runtime library once, uses the GTK thread only, then exits without running
//! a GTK event loop. No borrowed handles cross the process boundary.
use std::ffi::{c_char, c_int, c_ulong, c_void, CStr};
use std::ptr::null_mut;

pub type Rect = [i32; 4];
pub type Placement = (Rect, bool, bool);
type Handle = *mut c_void;
const STATIC_GRAVITY: i32 = 10;
const ALL_DIMENSIONS: i32 = 15;
const NORMAL: i32 = 0;

#[repr(C)]
struct Node {
    data: Handle,
    next: *mut Node,
    previous: *mut Node,
}

// Resolve GTK and GDK through Wnck's dependencies. A missing runtime or
// symbol must fail before any window moves, even on a partial installation.
macro_rules! bindings {
    ($($name:ident($($arg:ty),*) $(-> $ret:ty)?;)+) => {
        struct Api {
            $($name: unsafe extern "C" fn($($arg),*) $(-> $ret)?,)+
        }
        impl Api {
            /// Resolve the complete Wnck/GTK ABI needed by this process.
            /// Parameters: none.
            /// Returns: loaded functions or the unavailable library or symbol.
            fn load() -> Result<Self, String> {
                eprintln!("parameters=none");
                // SAFETY: Linux ABI signatures below match GTK 3 and Wnck 3.
                // Keep the library loaded until process exit.
                let api = unsafe {
                    let library = libc::dlopen(c"libwnck-3.so.0".as_ptr(), libc::RTLD_NOW);
                    if library.is_null() {
                        return Err("cannot load libwnck-3.so.0".into());
                    }
                    Self {
                        $($name: {
                            let name = concat!(stringify!($name), "\0");
                            let address = libc::dlsym(library, name.as_ptr().cast());
                            if address.is_null() {
                                return Err(format!("missing {}", stringify!($name)));
                            }
                            std::mem::transmute::<Handle, unsafe extern "C" fn($($arg),*) $(-> $ret)?>(address)
                        },)+
                    }
                };
                eprintln!("result=loaded");
                Ok(api)
            }
        }
    };
}

bindings! {
    gtk_init_check(*mut c_int, *mut *mut *mut c_char) -> c_int;
    gdk_display_get_default() -> Handle;
    gdk_display_get_n_monitors(Handle) -> c_int;
    gdk_display_get_monitor(Handle, c_int) -> Handle;
    gdk_monitor_get_geometry(Handle, *mut Rect);
    gdk_display_sync(Handle);
    wnck_screen_get_default() -> Handle;
    wnck_screen_force_update(Handle);
    wnck_screen_get_windows(Handle) -> *mut Node;
    wnck_screen_get_workspace(Handle, c_int) -> Handle;
    wnck_workspace_get_number(Handle) -> c_int;
    wnck_window_get_xid(Handle) -> c_ulong;
    wnck_window_get_pid(Handle) -> c_int;
    wnck_window_get_class_group_name(Handle) -> *const c_char;
    wnck_window_get_class_instance_name(Handle) -> *const c_char;
    wnck_window_get_role(Handle) -> *const c_char;
    wnck_window_get_name(Handle) -> *const c_char;
    wnck_window_get_transient(Handle) -> Handle;
    wnck_window_get_window_type(Handle) -> c_int;
    wnck_window_get_workspace(Handle) -> Handle;
    wnck_window_get_geometry(Handle, *mut c_int, *mut c_int, *mut c_int, *mut c_int);
    wnck_window_is_skip_tasklist(Handle) -> c_int;
    wnck_window_is_maximized(Handle) -> c_int;
    wnck_window_is_fullscreen(Handle) -> c_int;
    wnck_window_set_fullscreen(Handle, c_int);
    wnck_window_unmaximize(Handle);
    wnck_window_maximize(Handle);
    wnck_window_set_geometry(Handle, c_int, c_int, c_int, c_int, c_int, c_int);
    wnck_window_move_to_workspace(Handle, Handle);
}

pub struct Desktop {
    api: Api,
    screen: Handle,
    display: Handle,
    pub monitors: Vec<Rect>,
}

pub struct Window<'a> {
    desktop: &'a Desktop,
    handle: Handle,
    pub xid: String,
}

impl Desktop {
    /// Initialize X11 and snapshot monitor rectangles in device pixels.
    /// Parameters: none.
    /// Returns: the process's desktop or an error when X11 is unavailable.
    pub fn open() -> Result<Self, String> {
        eprintln!("parameters=none");
        // This runs before any worker thread or toolkit initialization.
        std::env::set_var("GDK_SCALE", "1");
        std::env::set_var("GDK_BACKEND", "x11");
        let api = Api::load()?;
        // SAFETY: GTK accepts null argc/argv. Use only its initialized, non-null objects.
        unsafe {
            if (api.gtk_init_check)(null_mut(), null_mut()) == 0 {
                return Err("X11 display unavailable".into());
            }
            let display = (api.gdk_display_get_default)();
            let screen = (api.wnck_screen_get_default)();
            if display.is_null() || screen.is_null() {
                return Err("cannot inspect X11 desktop".into());
            }
            (api.wnck_screen_force_update)(screen);
            let mut monitors = Vec::new();
            for index in 0..(api.gdk_display_get_n_monitors)(display) {
                let monitor = (api.gdk_display_get_monitor)(display, index);
                if !monitor.is_null() {
                    let mut rect = [0; 4];
                    (api.gdk_monitor_get_geometry)(monitor, &mut rect);
                    monitors.push(rect);
                }
            }
            eprintln!("result=desktop monitors={monitors:?}");
            Ok(Self {
                api,
                screen,
                display,
                monitors,
            })
        }
    }

    /// Collect visible task-list clients, limiting login to regular top-level windows.
    /// Parameters: self - open desktop; login - omit transient and non-normal windows.
    /// Returns: desktop-owned window handles keyed by their X11 identifiers.
    pub fn windows(&self, login: bool) -> Vec<Window<'_>> {
        eprintln!("self={self:p} login={login}");
        let mut windows = Vec::new();
        // SAFETY: Wnck owns the GList and its windows. We never iterate the
        // main loop or refresh the screen while the handles are in use.
        unsafe {
            let mut node = (self.api.wnck_screen_get_windows)(self.screen);
            while !node.is_null() {
                let handle = (*node).data;
                node = (*node).next;
                if (self.api.wnck_window_is_skip_tasklist)(handle) != 0
                    || login
                        && (!(self.api.wnck_window_get_transient)(handle).is_null()
                            || (self.api.wnck_window_get_window_type)(handle) != NORMAL)
                {
                    continue;
                }
                let xid = (self.api.wnck_window_get_xid)(handle).to_string();
                windows.push(Window {
                    desktop: self,
                    handle,
                    xid,
                });
            }
        }
        eprintln!("result={} windows", windows.len());
        windows
    }

    /// Wait for all issued X11 requests before the helper exits.
    /// Parameters: self - open desktop.
    /// Returns: None.
    pub fn sync(&self) {
        eprintln!("self={self:p}");
        // SAFETY: the display remains open throughout this process.
        unsafe { (self.api.gdk_display_sync)(self.display) };
        eprintln!("None");
    }
}

impl Window<'_> {
    /// Copy an optional Wnck string before the next toolkit call.
    /// Parameters: self - current window; getter - Wnck string accessor.
    /// Returns: owned text when the field is available.
    fn text(&self, getter: unsafe extern "C" fn(Handle) -> *const c_char) -> Option<String> {
        eprintln!("self={self:p} getter={getter:p}");
        // SAFETY: Wnck string accessors return a borrowed, nul-terminated string or null.
        let result = unsafe {
            let value = getter(self.handle);
            (!value.is_null()).then(|| CStr::from_ptr(value).to_string_lossy().into_owned())
        };
        eprintln!("result=<redacted>");
        result
    }

    /// Read the process and class used to reject reused window IDs.
    /// Parameters: self - current window.
    /// Returns: process ID and optional class name.
    pub fn identity(&self) -> (i32, Option<String>) {
        eprintln!("self={self:p}");
        // SAFETY: the current handle belongs to the borrowed desktop.
        let pid = unsafe { (self.desktop.api.wnck_window_get_pid)(self.handle) };
        let group = self.text(self.desktop.api.wnck_window_get_class_group_name);
        eprintln!("result=pid {pid} group=<redacted>");
        (pid, group)
    }

    /// Identify an application and hash its title for matching across logins.
    /// Parameters: self - current window.
    /// Returns: application key and truncated SHA-256 fingerprint.
    pub fn labels(&self) -> (String, String) {
        eprintln!("self={self:p}");
        use sha2::{Digest, Sha256};
        let api = &self.desktop.api;
        let key = [
            api.wnck_window_get_class_group_name,
            api.wnck_window_get_class_instance_name,
            api.wnck_window_get_role,
        ]
        .map(|getter| self.text(getter).unwrap_or_default())
        .join("/");
        let title = self.text(api.wnck_window_get_name).unwrap_or_default();
        let fingerprint = format!("{:x}", Sha256::digest(title.as_bytes()));
        eprintln!("result=<redacted>");
        (format!("app:{key}"), fingerprint[..16].to_owned())
    }

    /// Get geometry and states in the order used by saved layouts.
    /// Parameters: self - current window.
    /// Returns: pixel frame, maximized flag and fullscreen flag.
    pub fn placement(&self) -> Placement {
        eprintln!("self={self:p}");
        let api = &self.desktop.api;
        let (mut x, mut y, mut w, mut h) = (0, 0, 0, 0);
        // SAFETY: the four non-overlapping outputs are valid for the duration of the call.
        let result = unsafe {
            (api.wnck_window_get_geometry)(self.handle, &mut x, &mut y, &mut w, &mut h);
            (
                [x, y, w, h],
                (api.wnck_window_is_maximized)(self.handle) != 0,
                (api.wnck_window_is_fullscreen)(self.handle) != 0,
            )
        };
        eprintln!("result={result:?}");
        result
    }

    /// Return the current workspace number for an unpinned window.
    /// Parameters: self - current window.
    /// Returns: zero-based workspace number, or None for a pinned window.
    pub fn workspace(&self) -> Option<i32> {
        eprintln!("self={self:p}");
        let api = &self.desktop.api;
        // SAFETY: only query the workspace number of a non-null workspace.
        let result = unsafe {
            let workspace = (api.wnck_window_get_workspace)(self.handle);
            (!workspace.is_null()).then(|| (api.wnck_workspace_get_number)(workspace))
        };
        eprintln!("result={result:?}");
        result
    }

    /// Move only when both the current and target workspaces exist and differ.
    /// Parameters: self - current window; target - optional saved workspace.
    /// Returns: None.
    pub fn move_workspace(&self, target: Option<i32>) {
        eprintln!("self={self:p} target={target:?}");
        let api = &self.desktop.api;
        if let (Some(from), Some(to)) = (self.workspace(), target) {
            if from != to {
                // SAFETY: only move to an existing workspace of the same screen.
                unsafe {
                    let workspace = (api.wnck_screen_get_workspace)(self.desktop.screen, to);
                    if !workspace.is_null() {
                        (api.wnck_window_move_to_workspace)(self.handle, workspace);
                    }
                }
            }
        }
        eprintln!("None");
    }

    /// Restore a changed frame after removing states that prevent resizing.
    /// Parameters: self - current window; saved - target frame and window flags.
    /// Returns: None.
    pub fn restore(&self, saved: Placement) {
        eprintln!("self={self:p} saved={saved:?}");
        let api = &self.desktop.api;
        let current = self.placement();
        if current != saved {
            let ([x, y, w, h], maximized, fullscreen) = saved;
            // SAFETY: every operation uses this live Wnck handle on the GTK thread.
            unsafe {
                if current.2 {
                    (api.wnck_window_set_fullscreen)(self.handle, 0);
                }
                if current.1 {
                    (api.wnck_window_unmaximize)(self.handle);
                }
                (api.wnck_window_set_geometry)(
                    self.handle,
                    STATIC_GRAVITY,
                    ALL_DIMENSIONS,
                    x,
                    y,
                    w,
                    h,
                );
                if maximized {
                    (api.wnck_window_maximize)(self.handle);
                }
                if fullscreen {
                    (api.wnck_window_set_fullscreen)(self.handle, 1);
                }
            }
        }
        eprintln!("None");
    }
}
