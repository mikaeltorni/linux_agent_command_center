//! Field changes that apply only while a session row still matches.

use super::{rows, Row};
use crate::pytext;
use crate::state::registry::{project, text};
use serde::Deserialize;
use serde_json::Value;

/// One change to one row.
#[derive(Deserialize)]
pub struct Patch {
    pub(super) id: String,
    /// Fields that must still hold these values. Null also matches a missing field.
    #[serde(default)]
    pub(super) expected: Row,
    /// Launch variables that must still hold these values.
    #[serde(default)]
    pub(super) expected_env: Row,
    /// A number field that must not already be newer than the new value.
    #[serde(default)]
    pub(super) newest: Option<String>,
    pub(super) set: Row,
}

/// A native conversation to save in a row.
#[derive(Deserialize)]
pub struct Binding {
    id: String,
    runtime_id: String,
    require_unclaimed: bool,
    preserve_existing: bool,
}

/// Apply every patch whose row still matches.
///
/// Parameters: rows - all rows, updated in place; patches - requested changes.
/// Returns: whether a row changed, and the matching rows after their change.
pub fn patch(rows: &mut Row, patches: Vec<Patch>) -> (bool, Vec<Row>) {
    let (mut changed, mut matched) = (false, Vec::new());
    for patch in patches {
        let Some(row) = rows.get_mut(&patch.id).and_then(Value::as_object_mut) else { continue };
        // Callers read rows with current variable names, so compare in that form.
        let mut current = row.clone();
        rows::normalize(&mut current);
        let holds = |fields: &Row, wanted: &Row| {
            wanted.iter().all(|(key, value)| fields.get(key).unwrap_or(&Value::Null) == value)
        };
        let same = holds(&current, &patch.expected)
            && (patch.expected_env.is_empty()
                || current.get("launch_env").and_then(Value::as_object).is_some_and(|env| holds(env, &patch.expected_env)));
        let number = |fields: &Row, key: &str| fields.get(key).and_then(Value::as_f64).unwrap_or(0.0);
        let stale = patch.newest.is_some_and(|key| number(&current, &key) > number(&patch.set, &key));
        if !same || stale {
            continue;
        }
        for (key, value) in patch.set {
            if row.get(&key) != Some(&value) {
                row.insert(key, value);
                changed = true;
            }
        }
        matched.push(row.clone());
    }
    (changed, matched)
}

/// Save the native conversation of a row.
///
/// Parameters: rows - all rows, updated in place; binding - row, conversation and rules.
/// Returns: whether the row changed, and the row, or None when the binding is refused.
pub fn bind(rows: &mut Row, binding: Binding) -> (bool, Option<Row>) {
    let wanted = pytext::strip(&binding.runtime_id).to_owned();
    let Some(row) = rows.get(&binding.id).and_then(Value::as_object) else { return (false, None) };
    let (kind, saved) = (text(row, "kind"), text(row, "runtime_session_id"));
    let hooked = row.get("opencode_hook_session_id").filter(|value| !value.is_null());
    if wanted.is_empty()
        || (kind == "opencode" && hooked.is_some_and(|value| value.as_str() != Some(&wanted)))
        || ((binding.preserve_existing || kind == "antigravity") && !saved.is_empty() && saved != wanted)
        || (binding.require_unclaimed && claimed(rows, &binding.id, row, &wanted))
    {
        return (false, None);
    }
    let changed = saved != wanted;
    let row = rows[&binding.id].as_object_mut().expect("read above");
    if changed {
        row.insert("runtime_session_id".into(), wanted.into());
    }
    (changed, Some(row.clone()))
}

/// Tell whether another session of the same agent and project owns a conversation.
///
/// Parameters: rows - all rows; id - session to skip; own - its row; wanted - conversation ID.
/// Returns: true when it is taken.
fn claimed(rows: &Row, id: &str, own: &Row, wanted: &str) -> bool {
    rows.iter()
        .filter(|(key, _)| key.as_str() != id)
        .filter_map(|(_, row)| row.as_object())
        .any(|row| text(row, "kind") == text(own, "kind") && conversation(row) == wanted && project(row) == project(own))
}

/// Read the conversation a row is bound to or was asked to resume.
///
/// Parameters: row - session row.
/// Returns: the conversation ID, empty when unknown.
pub(super) fn conversation(row: &Row) -> String {
    eprintln!("row=<redacted>");
    let saved = text(row, "runtime_session_id");
    if !saved.is_empty() || text(row, "kind") != "opencode" {
        eprintln!("result=<redacted conversation>");
        return saved.to_owned();
    }
    let hooked = text(row, "opencode_hook_session_id");
    if !hooked.is_empty() {
        eprintln!("result=<redacted conversation>");
        return hooked.to_owned();
    }
    let command = row.get("launch_command").and_then(Value::as_array);
    let result = requested(command.into_iter().flatten().filter_map(Value::as_str));
    eprintln!("result=<redacted conversation>");
    result
}

/// Read the conversation named in an OpenCode command.
///
/// Parameters: command - program and arguments.
/// Returns: the ID, empty when absent, invalid or contradictory.
fn requested<'a>(command: impl Iterator<Item = &'a str>) -> String {
    let mut selected = "";
    let mut arguments = command.skip(1);
    while let Some(argument) = arguments.next() {
        let value = match argument {
            "--" => break,
            "--prompt" => {
                arguments.next();
                continue;
            }
            "--session" | "-s" => arguments.next().unwrap_or(""),
            _ => match argument.strip_prefix("--session=").or_else(|| argument.strip_prefix("-s=")) {
                Some(value) => value,
                None => continue,
            },
        };
        if value.is_empty() || value.starts_with('-') || (!selected.is_empty() && value != selected) {
            return String::new();
        }
        selected = value;
    }
    selected.to_owned()
}
