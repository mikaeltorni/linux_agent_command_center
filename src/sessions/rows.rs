//! Rules for one registry row: legacy names, transfer links and note links.

use crate::state::registry::text;
use serde_json::{Map, Value};
use std::collections::BTreeSet;

type Row = Map<String, Value>;

pub const SOURCE_TMUX: &str = "ACC_TRANSFER_SOURCE_TMUX";
pub const NOTE_ID: &str = "KBW_IN_PROGRESS_NOTE_ID";
pub const NOTES_FILE: &str = "KBW_NOTES_FILE";
pub const RECEIVER_TAG: &str = "context-transfer";
/// The spelling is part of the stored format.
pub const SOURCE_TAG: &str = "trasfered";

/// Source fields a receiver needs to read the history after the source closes.
const SNAPSHOT_FIELDS: [&str; 15] = [
    "id", "kind", "tmux_name", "project_path", "created_at", "copy_prompt", "launch_command",
    "observed_model", "observed_reasoning_effort", "thinking", "launch_env",
    "runtime_session_id", "pre_launch_runtime_session_id", "vibe_transcript_path", "transfer_source",
];

/// Tell whether Python would treat a value as false.
///
/// Parameters: value - stored value, or None when the key is missing.
/// Returns: true for missing, null, zero, false and empty values.
pub(crate) fn is_empty(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) => true,
        Some(Value::Bool(flag)) => !flag,
        Some(Value::Number(number)) => number.as_f64() == Some(0.0),
        Some(Value::String(text)) => text.is_empty(),
        Some(Value::Array(items)) => items.is_empty(),
        Some(Value::Object(fields)) => fields.is_empty(),
    }
}

/// Read a launch variable of a row.
///
/// Parameters: row - registry row; name - variable name.
/// Returns: the trimmed value, empty when missing.
pub fn launch_text<'a>(row: &'a Row, name: &str) -> &'a str {
    row.get("launch_env").and_then(Value::as_object).map_or("", |env| text(env, name))
}

/// Resolve legacy aliases without receiving any environment values.
/// Parameters: keys - original names with eligibility and nonempty flags.
/// Returns: new names paired with their source keys in assignment order.
pub(super) fn aliases(keys: Vec<(String, bool, bool)>) -> Vec<(String, String)> {
    eprintln!("keys=<redacted environment metadata>");
    let mut occupied: BTreeSet<_> = keys
        .iter()
        .filter(|(_, _, full)| *full)
        .map(|(key, _, _)| key.clone())
        .collect();
    let mut result = Vec::new();
    for (key, eligible, full) in keys {
        if !eligible {
            continue;
        }
        let suffix = match key.as_str() {
            "CODEX_AGENT_PROJECT_NAME" => Some("AGENT_PROJECT_NAME"),
            _ => key.strip_prefix("CODEX_AGENT_").or_else(|| key.strip_prefix("AGENT_COMMAND_CENTER_")),
        };
        let Some(suffix) = suffix else { continue };
        let target = format!("ACC_{suffix}");
        if !occupied.contains(&target) {
            if full {
                occupied.insert(target.clone());
            }
            result.push((target, key));
        }
    }
    eprintln!("result=<redacted aliases>");
    result
}

/// Add current names for launch variables saved under older names.
///
/// Parameters: row - registry row, updated in place.
/// Returns: None.
pub fn normalize(row: &mut Row) {
    eprintln!("row=<redacted>");
    let Some(env) = row.get_mut("launch_env").and_then(Value::as_object_mut) else {
        eprintln!("None");
        return;
    };
    let keys = env.iter().map(|(key, value)| {
        (key.clone(), !value.is_null() && value.as_str() != Some(""), !is_empty(Some(value)))
    }).collect();
    for (name, source) in aliases(keys) {
        env.insert(name, env[&source].clone());
    }
    eprintln!("None");
}

/// Copy the history fields of a transfer source.
///
/// Parameters: source - source row.
/// Returns: a row with only the history fields.
fn snapshot(source: &Row) -> Value {
    SNAPSHOT_FIELDS
        .iter()
        .filter_map(|field| Some((field.to_string(), source.get(*field)?.clone())))
        .collect::<Row>()
        .into()
}

/// Save the source snapshot on a receiver that is being recorded.
///
/// Parameters: rows - all rows; entry - new receiver, updated in place.
/// Returns: None.
pub fn attach_source(rows: &Row, entry: &mut Row) {
    let tmux = launch_text(entry, SOURCE_TMUX);
    let id = text(entry, "id");
    let source = rows.values().filter_map(Value::as_object).find(|row| {
        !tmux.is_empty() && row.get("tmux_name").and_then(Value::as_str) == Some(tmux) && text(row, "id") != id
    });
    let saved = rows.get(id).and_then(|row| row.get("transfer_source")).filter(|saved| saved.is_object());
    if let Some(link) = source.map(snapshot).or_else(|| saved.cloned()) {
        entry.insert("transfer_source".into(), link);
    }
}

/// Delete a row after refreshing the snapshot on every receiver linked to it.
///
/// Parameters: rows - all rows, updated in place; id - row to delete.
/// Returns: whether the row existed.
pub fn remove(rows: &mut Row, id: &str) -> bool {
    let Some(source) = rows.shift_remove(id) else { return false };
    let Some(source) = source.as_object() else { return true };
    let Some(tmux) = source.get("tmux_name").and_then(Value::as_str).filter(|name| !name.is_empty()) else {
        return true;
    };
    for row in rows.values_mut().filter_map(Value::as_object_mut) {
        let link = row.get("launch_env").and_then(|env| env.get(SOURCE_TMUX)).and_then(Value::as_str);
        if link == Some(tmux) {
            row.insert("transfer_source".into(), snapshot(source));
        }
    }
    true
}

/// Take a note link away from every other session.
///
/// Parameters: rows - all rows, updated in place; id - session that keeps the note; note - note ID.
/// Returns: the sessions that lost the link, sorted.
pub fn unlink_note(rows: &mut Row, id: &str, note: &str) -> Vec<String> {
    let mut displaced = Vec::new();
    if note.is_empty() {
        return displaced;
    }
    for (key, row) in rows.iter_mut().filter(|(key, _)| key.as_str() != id) {
        let Some(row) = row.as_object_mut() else { continue };
        if launch_text(row, NOTE_ID) != note {
            continue;
        }
        if let Some(env) = row.get_mut("launch_env").and_then(Value::as_object_mut) {
            env.shift_remove(NOTE_ID);
            env.shift_remove(NOTES_FILE);
        }
        displaced.push(key.clone());
    }
    displaced.sort();
    displaced
}

/// Add the source tag once and keep every other tag.
///
/// Parameters: row - source row, updated in place.
/// Returns: whether the tag was added.
pub fn tag_source(row: &mut Row) -> bool {
    let mut tags = row.get("session_tags").and_then(Value::as_array).cloned().unwrap_or_default();
    if tags.iter().any(|tag| tag == SOURCE_TAG) {
        return false;
    }
    tags.push(SOURCE_TAG.into());
    row.insert("session_tags".into(), tags.into());
    true
}

/// Give the note link and transfer eligibility of a failed receiver back to its source.
///
/// Parameters: rows - all rows, updated in place; receiver - receiver session ID.
/// Returns: whether the source was found and restored.
pub fn restore_source(rows: &mut Row, receiver: &str) -> bool {
    let Some(row) = rows.get(receiver).and_then(Value::as_object) else { return false };
    let tmux = launch_text(row, SOURCE_TMUX).to_owned();
    let source = rows.iter().find(|(_, row)| row.get("tmux_name").and_then(Value::as_str) == Some(&tmux));
    let Some(source) = source.map(|(key, _)| key.clone()) else { return false };
    let mut links = Vec::new();
    if let Some(env) = rows[receiver].get_mut("launch_env").and_then(Value::as_object_mut) {
        links.extend([NOTE_ID, NOTES_FILE].iter().filter_map(|name| Some((*name, env.shift_remove(*name)?))));
        env.shift_remove(SOURCE_TMUX);
    }
    let Some(row) = rows[&source].as_object_mut() else { return false };
    if !row.get("launch_env").is_some_and(Value::is_object) {
        row.insert("launch_env".into(), Row::new().into());
    }
    for (name, value) in links.into_iter().filter(|(_, value)| !is_empty(Some(value))) {
        row["launch_env"][name] = value;
    }
    let mut tags = row.get("session_tags").and_then(Value::as_array).cloned().unwrap_or_default();
    tags.retain(|tag| tag != SOURCE_TAG);
    row.insert("session_tags".into(), tags.into());
    true
}
