//! Remembers which terminals were hidden, so they can come back later.

use super::timer::number;
use crate::pytext;
use crate::state::store;
use crate::pyjson;
use serde::Serialize;
use serde_json::{json, Value};
use std::fs::File;
use std::io;
use std::path::Path;

const FILE: &str = "rate-limit-hidden.json";

/// One hidden terminal. Fields are in the order of the file.
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct Hidden {
    pub window_id: String,
    pub tmux_name: String,
    pub kind: String,
    pub codex_instance: String,
    /// End of the limit when the terminal was hidden, or zero when unknown.
    pub deadline: i64,
    pub hidden_at: f64,
}

/// Keep other programs from changing the list.
///
/// Parameters: root - tracker state directory.
/// Returns: the lock, released when dropped, or the file error.
pub fn lock(root: &Path) -> io::Result<File> {
    store::lock(&root.join("rate-limit-hidden.lock"))
}

/// Read the hidden terminals.
///
/// Parameters: root - tracker state directory.
/// Returns: the terminals; none when the file is missing or damaged, so that hiding still works.
pub fn read(root: &Path) -> Vec<Hidden> {
    let saved = store::read(&root.join(FILE)).unwrap_or_else(|error| {
        eprintln!("Cannot read the hidden terminals: {error}");
        Default::default()
    });
    saved.get("hidden").and_then(Value::as_array).into_iter().flatten().filter_map(entry).collect()
}

/// Read one entry of the list.
///
/// Parameters: row - saved entry.
/// Returns: the terminal, or None without a window or session.
fn entry(row: &Value) -> Option<Hidden> {
    let text = |name: &str| match row.get(name) {
        Some(Value::String(text)) => pytext::strip(text).to_string(),
        Some(Value::Number(number)) => number.to_string(),
        _ => String::new(),
    };
    let number = |name: &str| row.get(name).and_then(number).unwrap_or(0.0);
    let hidden = Hidden {
        window_id: text("window_id"),
        tmux_name: text("tmux_name"),
        kind: text("kind").to_lowercase(),
        codex_instance: text("codex_instance"),
        deadline: number("deadline") as i64,
        hidden_at: number("hidden_at"),
    };
    (!hidden.window_id.is_empty() && !hidden.tmux_name.is_empty()).then_some(hidden)
}

/// Replace the list while its lock is held.
///
/// Parameters: root - tracker state directory; hidden - terminals to remember.
/// Returns: nothing, or the file error.
pub fn write(root: &Path, hidden: &[Hidden]) -> io::Result<()> {
    let text = pyjson::dumps(&json!({ "hidden": hidden }), Some(2), true) + "\n";
    store::replace(&root.join(FILE), &root.join(format!("{FILE}.tmp")), &text)
}
