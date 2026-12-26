//! Reads the state of many X11 windows in a few round trips.
//!
//! The outline helper follows every terminal many times a second. All requests
//! of one stage are sent before the first answer is awaited, so the cost does
//! not grow by several round trips for each terminal.

use serde::Serialize;
use std::collections::{HashMap, HashSet};
use std::error::Error;
use x11rb::connection::Connection;
use x11rb::cookie::Cookie;
use x11rb::errors::{ConnectionError, ReplyError};
use x11rb::protocol::xproto::{
    Atom, AtomEnum, ConnectionExt, GetGeometryReply, GetPropertyReply, QueryTreeReply,
};
use x11rb::rust_connection::RustConnection;

/// Longest property read, in 32-bit units.
const MAX_ITEMS: u32 = 1024;
/// Deepest window nesting followed towards the root.
const MAX_DEPTH: usize = 32;

/// State of one window; absent parts could not be read.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct WindowState {
    /// Position on the root window and size.
    pub client_box: Option<(i32, i32, i32, i32)>,
    /// Position inside the parent and size.
    pub geometry: Option<(i32, i32, i32, i32)>,
    pub extents: Vec<u32>,
    pub desktop: Vec<u32>,
    pub hidden: bool,
    /// Outermost ancestor below the root.
    pub toplevel: Option<u32>,
    pub toplevel_geometry: Option<(i32, i32, i32, i32)>,
    pub toplevel_children: Vec<u32>,
}

/// Open connection and the property names it uses.
pub struct Reader {
    connection: RustConnection,
    root: u32,
    pub extents: Atom,
    pub desktop: Atom,
    state: Atom,
    pub hidden: Atom,
}

/// Turn a refused request into nothing, keeping lost connections as errors.
///
/// Parameters: reply - answer of one request.
/// Returns: the answer, or None when the window is gone.
fn optional<T>(reply: Result<T, ReplyError>) -> Result<Option<T>, ConnectionError> {
    match reply {
        Ok(value) => Ok(Some(value)),
        Err(ReplyError::X11Error(_)) => Ok(None),
        Err(ReplyError::ConnectionError(error)) => Err(error),
    }
}

/// Convert a geometry answer.
///
/// Parameters: reply - geometry of one window.
/// Returns: x, y, width and height.
fn area(reply: &GetGeometryReply) -> (i32, i32, i32, i32) {
    (reply.x.into(), reply.y.into(), reply.width.into(), reply.height.into())
}

/// Read 32-bit property values.
///
/// Parameters: reply - property answer, if any.
/// Returns: the values; empty when unset or of another size.
fn values(reply: Option<GetPropertyReply>) -> Vec<u32> {
    reply.and_then(|reply| reply.value32().map(Iterator::collect)).unwrap_or_default()
}

type Requests<'a, T> = Vec<Cookie<'a, RustConnection, T>>;

impl Reader {
    /// Connect to the display named by the environment.
    ///
    /// Parameters: none.
    /// Returns: the reader, or why the display is unavailable.
    pub fn open() -> Result<Self, Box<dyn Error>> {
        let (connection, screen) = x11rb::connect(None)?;
        let root = connection.setup().roots[screen].root;
        let names = ["_NET_FRAME_EXTENTS", "_NET_WM_DESKTOP", "_NET_WM_STATE", "_NET_WM_STATE_HIDDEN"];
        let requests = names
            .iter()
            .map(|name| connection.intern_atom(false, name.as_bytes()))
            .collect::<Result<Vec<_>, _>>()?;
        let atoms = requests
            .into_iter()
            .map(|request| request.reply().map(|reply| reply.atom))
            .collect::<Result<Vec<_>, _>>()?;
        Ok(Self { root, extents: atoms[0], desktop: atoms[1], state: atoms[2], hidden: atoms[3], connection })
    }

    /// Ask for one property of every window.
    ///
    /// Parameters: windows - window IDs; name - property; kind - value type.
    /// Returns: the pending requests in window order.
    fn properties(
        &self,
        windows: &[u32],
        name: Atom,
        kind: AtomEnum,
    ) -> Result<Requests<'_, GetPropertyReply>, ConnectionError> {
        windows
            .iter()
            .map(|window| self.connection.get_property(false, *window, name, kind, 0, MAX_ITEMS))
            .collect()
    }

    /// Ask for the parent and children of every window.
    ///
    /// Parameters: windows - window IDs.
    /// Returns: the answers by window; closed windows are absent.
    fn trees(&self, windows: &HashSet<u32>) -> Result<HashMap<u32, QueryTreeReply>, ConnectionError> {
        let requests = windows
            .iter()
            .map(|window| Ok((*window, self.connection.query_tree(*window)?)))
            .collect::<Result<Vec<_>, ConnectionError>>()?;
        let mut trees = HashMap::new();
        for (window, request) in requests {
            if let Some(tree) = optional(request.reply())? {
                trees.insert(window, tree);
            }
        }
        Ok(trees)
    }

    /// Read the ancestors of every window up to the root.
    ///
    /// Parameters: windows - window IDs.
    /// Returns: the outermost ancestor of each window, and all trees read.
    #[allow(clippy::type_complexity)]
    fn toplevels(
        &self,
        windows: &[u32],
    ) -> Result<(HashMap<u32, u32>, HashMap<u32, QueryTreeReply>), ConnectionError> {
        let mut trees = HashMap::new();
        let mut wanted: HashSet<u32> = windows.iter().copied().collect();
        for _ in 0..MAX_DEPTH {
            if wanted.is_empty() {
                break;
            }
            let found = self.trees(&wanted)?;
            wanted = found.values().map(|tree| tree.parent).collect();
            trees.extend(found);
            wanted.retain(|parent| *parent != 0 && *parent != self.root && !trees.contains_key(parent));
        }
        let mut toplevels = HashMap::new();
        for window in windows {
            let mut current = *window;
            for _ in 0..MAX_DEPTH {
                match trees.get(&current).map(|tree| tree.parent) {
                    Some(parent) if parent == self.root => {
                        toplevels.insert(*window, current);
                        break;
                    }
                    Some(parent) if parent != 0 => current = parent,
                    _ => break,
                }
            }
        }
        Ok((toplevels, trees))
    }

    /// Read the state of several windows.
    ///
    /// Parameters: windows - window IDs.
    /// Returns: one state per window in the same order, or a lost connection.
    pub fn read(&self, windows: &[u32]) -> Result<Vec<WindowState>, ConnectionError> {
        let geometries =
            windows.iter().map(|window| self.connection.get_geometry(*window)).collect::<Result<Vec<_>, _>>()?;
        let positions = windows
            .iter()
            .map(|window| self.connection.translate_coordinates(*window, self.root, 0, 0))
            .collect::<Result<Vec<_>, _>>()?;
        let extents = self.properties(windows, self.extents, AtomEnum::CARDINAL)?;
        let desktops = self.properties(windows, self.desktop, AtomEnum::CARDINAL)?;
        let states = self.properties(windows, self.state, AtomEnum::ATOM)?;
        let (toplevels, trees) = self.toplevels(windows)?;
        let frames: HashSet<u32> = toplevels.values().copied().collect();
        let frames = frames
            .into_iter()
            .map(|frame| Ok((frame, self.connection.get_geometry(frame)?)))
            .collect::<Result<Vec<_>, ConnectionError>>()?;
        let mut frame_areas = HashMap::new();
        for (frame, request) in frames {
            if let Some(reply) = optional(request.reply())? {
                frame_areas.insert(frame, area(&reply));
            }
        }
        let mut result = Vec::with_capacity(windows.len());
        let requests = geometries.into_iter().zip(positions).zip(extents).zip(desktops).zip(states);
        for (window, ((((geometry, position), extents), desktop), state)) in windows.iter().zip(requests) {
            let geometry = optional(geometry.reply())?;
            let border = geometry.as_ref().map_or(0, |reply| i32::from(reply.border_width));
            let geometry = geometry.map(|reply| area(&reply));
            let position = optional(position.reply())?;
            let toplevel = toplevels.get(window).copied();
            result.push(WindowState {
                // The box starts at the outer edge of the border.
                client_box: geometry.zip(position).map(|((_, _, width, height), at)| {
                    (i32::from(at.dst_x) - border, i32::from(at.dst_y) - border, width, height)
                }),
                geometry,
                extents: values(optional(extents.reply())?),
                desktop: values(optional(desktop.reply())?),
                hidden: values(optional(state.reply())?).contains(&self.hidden),
                toplevel,
                toplevel_geometry: toplevel.and_then(|frame| frame_areas.get(&frame).copied()),
                toplevel_children: toplevel
                    .and_then(|frame| trees.get(&frame))
                    .map(|tree| tree.children.clone())
                    .unwrap_or_default(),
            });
        }
        Ok(result)
    }
}
