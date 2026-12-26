//! Reads the project settings that Agent Command Center shares between its interfaces.

use super::resolve::{expand_home, physical};
use super::{integer, workspace};
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::env;
use std::fs;
use std::io::ErrorKind;
use std::path::PathBuf;

const DEFAULT_WORKSPACE: i64 = 6;
/// Fields owned by the shared catalog; others are kept from the notes document.
const PROJECT_FIELDS: [&str; 10] = [
    "id", "name", "color", "path", "hidden", "workspace", "vibe", "cannot_one_agent", "label",
    "agent_codex_instance",
];

/// Locate the shared settings.
///
/// Parameters: none.
/// Returns: the settings path, which may not exist.
fn path() -> PathBuf {
    let set = |name: &str| env::var(name).ok().filter(|value| !value.is_empty());
    if let Some(configured) = set("ACC_PROJECTS_FILE") {
        return expand_home(&configured);
    }
    let root = set("XDG_CONFIG_HOME").map_or_else(|| expand_home("~/.config"), PathBuf::from);
    root.join("agent-command-center/projects.json")
}

/// Read the shared settings.
///
/// Parameters: none.
/// Returns: the settings, empty before the first save, or why they are unusable.
pub fn read() -> Result<Map<String, Value>, String> {
    let text = match fs::read_to_string(path()) {
        Ok(text) => text,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(Map::new()),
        Err(error) => return Err(error.to_string()),
    };
    match serde_json::from_str(&text).map_err(|error| error.to_string())? {
        Value::Object(document) => Ok(document),
        _ => Err("ACC project settings must be a JSON object".into()),
    }
}

/// Read the workspace of projects without their own.
///
/// Parameters: none.
/// Returns: the workspace, nothing when it is turned off, or why the setting is unusable.
pub fn default_workspace() -> Result<Option<i64>, String> {
    let chosen = env::var("ACC_DEFAULT_WORKSPACE").unwrap_or_default();
    let chosen = crate::pytext::strip(&chosen);
    let value = if chosen.is_empty() {
        match read()?.get("default_workspace") {
            None => return Ok(Some(DEFAULT_WORKSPACE)),
            Some(Value::Null) => return Ok(None),
            Some(value) => integer(Some(value)),
        }
    } else {
        chosen.parse().ok()
    };
    value.and_then(workspace).map(Some).ok_or_else(invalid_workspace)
}

/// Describe a workspace outside the supported range.
///
/// Parameters: none.
/// Returns: the message.
fn invalid_workspace() -> String {
    "Workspace must be an integer from 1 through 10".into()
}

/// Check the shared catalog.
///
/// Parameters: rows - project records.
/// Returns: nothing, or the first problem.
fn validate(rows: &[Value]) -> Result<(), String> {
    if rows.len() > 50 {
        return Err("projects must be a list of at most 50 entries".into());
    }
    let mut ids = HashSet::new();
    for row in rows {
        let id = row["id"].as_str().unwrap_or_default();
        if id.is_empty() || !ids.insert(id) {
            return Err("projects require unique stable ids".into());
        }
        if crate::pytext::strip(row["name"].as_str().unwrap_or_default()).is_empty() {
            return Err("project name must not be blank".into());
        }
        let channels = row["color"].as_array().map(Vec::as_slice).unwrap_or_default();
        if channels.len() != 3 || !channels.iter().all(|channel| channel.as_u64().is_some_and(|value| value <= 255)) {
            return Err("color must contain three integer channels from 0 through 255".into());
        }
    }
    Ok(())
}

/// Combine the shared catalog and workspace choices with one document's projects.
///
/// Parameters: legacy - project records of a notes document.
/// Returns: the effective records, or why the shared settings are unusable.
pub fn project_rows(legacy: &[Value]) -> Result<Vec<Value>, String> {
    let document = read()?;
    let mut rows = legacy.to_vec();
    if let Some(shared) = document.get("projects") {
        rows = shared.as_array().cloned().ok_or("projects must be a list of at most 50 entries")?;
        validate(&rows)?;
        if document.get("notes_source").is_some_and(|source| !source.is_null()) {
            let removed = document.get("removed_projects").and_then(Value::as_array);
            let known = |id: &Value| {
                rows.iter().any(|row| row["id"] == *id) || removed.is_some_and(|removed| removed.contains(id))
            };
            let added: Vec<Value> = legacy
                .iter()
                .filter(|row| row["id"].as_str().is_some_and(|id| !id.is_empty()) && !known(&row["id"]))
                .cloned()
                .collect();
            rows.extend(added);
        }
        validate(&rows)?;
    }
    let overrides = document.get("workspace_overrides").and_then(Value::as_object);
    rows.iter().filter(|row| row.is_object()).map(|row| effective(row, legacy, overrides)).collect()
}

/// Apply one record's kept fields and workspace choice.
///
/// Parameters: row - catalog record; legacy - document records; overrides - workspace by project path.
/// Returns: the effective record, or why its workspace is unusable.
fn effective(row: &Value, legacy: &[Value], overrides: Option<&Map<String, Value>>) -> Result<Value, String> {
    let mut updated = Map::new();
    if let Some(old) = legacy.iter().rev().find(|old| old.get("id") == row.get("id")).and_then(Value::as_object) {
        updated.extend(old.iter().filter(|(key, _)| !PROJECT_FIELDS.contains(&key.as_str())).map(|(k, v)| (k.clone(), v.clone())));
    }
    updated.extend(row.as_object().into_iter().flatten().map(|(key, value)| (key.clone(), value.clone())));
    let path = row["path"].as_str().filter(|path| !path.is_empty()).map(|path| physical(&expand_home(path)));
    if let Some(choice) = path.and_then(|path| overrides?.get(path.to_str()?)) {
        if choice.is_null() {
            updated.remove("workspace");
        } else {
            let number = integer(Some(choice)).and_then(workspace).ok_or_else(invalid_workspace)?;
            updated.insert("workspace".into(), number.into());
        }
    }
    Ok(Value::Object(updated))
}
