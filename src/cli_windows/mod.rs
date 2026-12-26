//! Permanent numbers of agent windows, and which agents have finished.
//!
//! `ids` numbers windows, `done` records finished ones, `select` answers `acc w`.

pub mod done;
pub mod ids;
pub mod select;

use serde_json::{Map, Value};
use std::path::Path;

/// One published or live window; callers may add fields of their own.
pub type Row = Map<String, Value>;

/// Read a field as Python's `str(value or '')` would, without outer spaces.
///
/// Parameters: row - window; name - field.
/// Returns: the text, empty for a missing, null, zero or false value.
pub fn text(row: &Row, name: &str) -> String {
    match row.get(name) {
        Some(Value::String(value)) => crate::pytext::strip(value).to_owned(),
        Some(Value::Number(value)) if value.as_f64() != Some(0.0) => value.to_string(),
        Some(Value::Bool(true)) => "True".into(),
        _ => String::new(),
    }
}

/// Read a whole number stored as a number or as text.
///
/// Parameters: value - field value.
/// Returns: the number, or nothing for any other value, flags included.
pub fn integer(value: Option<&Value>) -> Option<i64> {
    match value? {
        Value::Number(number) => number.as_i64().or_else(|| number.as_f64().map(|float| float as i64)),
        Value::String(text) => text.trim().parse().ok(),
        _ => None,
    }
}

/// Tell whether a window still works, by its flag or else its phase.
///
/// Parameters: row - window.
/// Returns: true unless the window is finished.
pub fn in_progress(row: &Row) -> bool {
    match row.get("in_progress") {
        None | Some(Value::Null) => text(row, "phase").to_uppercase() != "DONE",
        Some(Value::Bool(flag)) => *flag,
        Some(other) => integer(Some(other)) != Some(0),
    }
}

/// Name the agent of a window.
///
/// Parameters: row - window.
/// Returns: the first usable identity, or an empty text.
pub fn identity(row: &Row) -> String {
    ["instance_id", "note_id", "tmux_name", "key"]
        .iter()
        .map(|name| text(row, name))
        .find(|value| !value.is_empty())
        .unwrap_or_default()
}

/// Read a JSON file of the state folder.
///
/// Parameters: path - file.
/// Returns: its value, null when it is missing or damaged.
fn read_json(path: &Path) -> Value {
    std::fs::read_to_string(path)
        .ok()
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default()
}

/// Keep the first copy of each non-empty text.
///
/// Parameters: items - texts in order.
/// Returns: trimmed, distinct texts in the same order.
fn distinct<'a>(items: impl IntoIterator<Item = &'a str>) -> Vec<String> {
    let mut found: Vec<String> = Vec::new();
    for item in items.into_iter().map(str::trim) {
        if !item.is_empty() && !found.iter().any(|known| known == item) {
            found.push(item.to_owned());
        }
    }
    found
}
