//! Reads the badge numbers that the outline helper publishes, and picks a window.

use super::grid::{neighbor, Area, Direction, Tile};
use serde_json::Value;
use std::path::{Path, PathBuf};

/// A numbered terminal as the outline helper last saw it.
#[derive(Clone, Debug)]
pub struct Window {
    pub note_id: String,
    pub number: i64,
    /// X11 window ID, 0 when unknown.
    pub id: i64,
    pub desktop: Option<i64>,
    pub area: Area,
    pub monitor: Option<usize>,
}

/// Locate the folder with the published state.
///
/// Parameters: none; reads the environment.
/// Returns: ACC_STATE_DIR, else the tracker's folder.
pub fn state_dir() -> PathBuf {
    let named = |name| std::env::var(name).ok().filter(|value| !value.is_empty());
    let chosen = named("ACC_STATE_DIR").or_else(|| named("ACC_TRACKER_STATE_DIR"));
    match chosen.as_deref().map(crate::pytext::strip) {
        Some(path) if !path.is_empty() => path.into(),
        _ => crate::state::home_dir().join(".local/state/codex-agent-tracker"),
    }
}

/// Read one published row.
///
/// Parameters: row - JSON object.
/// Returns: the window, or None when a field is missing or unusable.
fn window(row: &Value) -> Option<Window> {
    let number = |name: &str| row.get(name)?.as_i64();
    // Older helpers publish no monitor.
    let optional = |value: Option<&Value>| match value {
        None | Some(Value::Null) => Some(None),
        Some(value) => value.as_i64().map(Some),
    };
    Some(Window {
        note_id: row.get("note_id")?.as_str()?.to_string(),
        number: number("number")?,
        id: number("x11_id")?,
        desktop: optional(Some(row.get("desktop")?))?,
        area: [number("x")?, number("y")?, number("width")?, number("height")?].into(),
        monitor: optional(row.get("monitor"))?.map(usize::try_from).transpose().ok()?,
    })
}

/// Read the published windows.
///
/// Parameters: folder - state folder.
/// Returns: the usable rows, none when the file is missing or damaged.
pub fn read(folder: &Path) -> Vec<Window> {
    let text = std::fs::read(folder.join("outline_window_index.json")).unwrap_or_default();
    let document: Value = serde_json::from_slice(&text).unwrap_or_default();
    let rows = document.get("windows").and_then(Value::as_array);
    let windows: Vec<Window> = rows.into_iter().flatten().filter_map(window).collect();
    eprintln!("index::read windows={}", windows.len());
    windows
}

/// Find the terminal with a badge number.
///
/// Parameters: windows - published windows; number - badge; desktop - current workspace, None when unknown.
/// Returns: the window, or None when that number is not on this workspace.
pub fn by_number(windows: &[Window], number: i64, desktop: Option<i64>) -> Option<&Window> {
    windows
        .iter()
        .filter(|window| window.number == number && window.id != 0)
        .find(|window| desktop.is_none() || window.desktop.is_none() || window.desktop == desktop)
}

/// Find the terminal of a note.
///
/// Parameters: windows - published windows; note_id - exact ID.
/// Returns: the window, or None when it is not published.
pub fn by_note<'a>(windows: &'a [Window], note_id: &str) -> Option<&'a Window> {
    windows.iter().find(|window| window.note_id == note_id && window.id != 0)
}

/// Find the terminal one arrow step from the focused one.
///
/// Parameters: windows - published windows; direction - step; active - focused X11 window;
///   desktop - current workspace.
/// Returns: the window, or None at the edge. From another application the step enters at number 1.
pub fn by_direction(
    windows: &[Window],
    direction: Direction,
    active: Option<i64>,
    desktop: Option<i64>,
) -> Option<&Window> {
    let find = |key: &str| windows.iter().find(|window| window.id != 0 && window.id.to_string() == key);
    let Some(current) = active.and_then(|id| find(&id.to_string())) else {
        eprintln!("index::by_direction outside the terminals, entering at number 1");
        return by_number(windows, 1, desktop);
    };
    let tiles: Vec<Tile> = windows
        .iter()
        .filter(|window| window.id != 0)
        .map(|window| Tile {
            key: window.id.to_string(),
            desktop: window.desktop,
            area: window.area,
            monitor: window.monitor,
            order: Some(window.number),
        })
        .collect();
    neighbor(&tiles, &current.id.to_string(), direction).and_then(|tile| find(&tile.key))
}
