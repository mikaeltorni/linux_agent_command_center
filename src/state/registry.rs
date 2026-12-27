//! Session registry: one row for each agent session ACC can reopen.
use super::store;
use crate::pytext;
use serde_json::{Map, Value};
use std::io;
use std::path::{Path, PathBuf};

pub type Row = Map<String, Value>;

/// Locate the registry and its lock.
/// Parameters: root - tracker state directory.
/// Returns: the registry path, then the lock path.
pub fn paths(root: &Path) -> (PathBuf, PathBuf) {
    (root.join("sessions/registry.json"), root.join("sessions/registry.lock"))
}

/// Read a text field the way Python's `str(row.get(key) or "").strip()` does.
/// Parameters: row - registry row; key - field name.
/// Returns: the trimmed text, empty when missing or not text.
pub fn text<'a>(row: &'a Row, key: &str) -> &'a str {
    row.get(key).and_then(Value::as_str).map_or("", pytext::strip)
}

/// Read every session row.
/// Parameters: root - tracker state directory.
/// Returns: rows by session ID, or an error for an unreadable registry.
pub fn sessions(root: &Path) -> io::Result<Map<String, Value>> {
    Ok(match store::read(&paths(root).0)?.remove("sessions") {
        Some(Value::Object(rows)) => rows,
        _ => Map::new(),
    })
}

/// Read one session row.
/// Parameters: root - tracker state directory; id - ACC session ID.
/// Returns: the row, None when absent, or an error for an unreadable registry.
pub fn get(root: &Path, id: &str) -> io::Result<Option<Row>> {
    Ok(match sessions(root)?.remove(id) {
        Some(Value::Object(row)) if !row.is_empty() => Some(row),
        _ => None,
    })
}

/// Record the native conversation of a session.
///
/// Every rule is checked under the lock against the current rows, so two
/// sessions started together cannot claim the same conversation.
/// Parameters: root - state directory; id - ACC session; runtime_id - native conversation;
///     transcript - native conversation directory to record with it, when known.
/// Returns: whether the row now holds this conversation, or a file error.
pub fn bind_runtime(root: &Path, id: &str, runtime_id: &str, transcript: Option<&Path>) -> io::Result<bool> {
    let runtime_id = pytext::strip(runtime_id);
    let (path, lock) = paths(root);
    let mut bound = false;
    store::update(&path, &lock, |document| {
        let Some(rows) = document.get_mut("sessions").and_then(Value::as_object_mut) else { return false };
        let Some(row) = rows.get(id).and_then(Value::as_object) else { return false };
        if !accepts(row, runtime_id) || claimed(rows, id, row, runtime_id) {
            return false;
        }
        let Some(row) = rows.get_mut(id).and_then(Value::as_object_mut) else { return false };
        let before = row.clone();
        row.insert("runtime_session_id".into(), runtime_id.into());
        if let Some(transcript) = transcript {
            row.insert("vibe_transcript_path".into(), transcript.to_string_lossy().into());
        }
        bound = true;
        *row != before
    })?;
    eprintln!("registry::bind_runtime bound={bound}");
    Ok(bound)
}

/// Record a conversation that the agent itself reported, when the row has none.
/// Parameters: root - state directory; id - ACC session; runtime_id - native conversation.
/// Returns: whether the row took it, or a file error. Another session may already own the conversation.
pub fn claim_runtime(root: &Path, id: &str, runtime_id: &str) -> io::Result<bool> {
    let (path, lock) = paths(root);
    let changed = store::update(&path, &lock, |document| {
        let Some(rows) = document.get_mut("sessions").and_then(Value::as_object_mut) else { return false };
        let Some(row) = rows.get(id).and_then(Value::as_object) else { return false };
        if !text(row, "runtime_session_id").is_empty() || claimed(rows, id, row, runtime_id) {
            return false;
        }
        rows[id]["runtime_session_id"] = runtime_id.into();
        true
    })?;
    eprintln!("registry::claim_runtime changed={changed}");
    Ok(changed)
}

/// Tell whether a row may take a conversation.
/// Parameters: row - session row; runtime_id - proposed conversation.
/// Returns: false for an empty ID, the one seen before launch, or a different existing one.
pub(crate) fn accepts(row: &Row, runtime_id: &str) -> bool {
    eprintln!("row=<redacted> runtime_id=<redacted>");
    let existing = text(row, "runtime_session_id");
    let accepted = !runtime_id.is_empty()
        && runtime_id != text(row, "pre_launch_runtime_session_id")
        && (existing.is_empty() || existing == runtime_id);
    eprintln!("{accepted}");
    accepted
}

/// Tell whether another session of the same agent and project owns a conversation.
/// Parameters: rows - all rows; id - session to skip; own - its row; runtime_id - conversation.
/// Returns: true when it is taken.
fn claimed(rows: &Map<String, Value>, id: &str, own: &Row, runtime_id: &str) -> bool {
    rows.iter().filter(|(key, _)| key.as_str() != id).filter_map(|(_, row)| row.as_object()).any(|row| {
        text(row, "runtime_session_id") == runtime_id
            && text(row, "kind") == text(own, "kind")
            && project(row) == project(own)
    })
}

/// Resolve the project of a row for comparison.
/// Parameters: row - session row.
/// Returns: the path without symlinks, or as recorded when it no longer exists.
pub(crate) fn project(row: &Row) -> PathBuf {
    let path = PathBuf::from(text(row, "project_path"));
    path.canonicalize().unwrap_or(path)
}
