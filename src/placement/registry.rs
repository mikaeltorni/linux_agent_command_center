//! Reads the project settings that Agent Command Center shares between its interfaces.

use super::resolve::{expand_home, physical};
use super::{integer, workspace};
use crate::nvidia_proxy::translate::truthy;
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::collections::HashSet;
use std::env;
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};

mod merge;
mod write;

const DEFAULT_WORKSPACE: i64 = 6;
/// Fields owned by the shared catalog; others are kept from the notes document.
const PROJECT_FIELDS: [&str; 10] = [
    "id", "name", "color", "path", "hidden", "workspace", "vibe", "cannot_one_agent", "label",
    "agent_codex_instance",
];

/// One public registry operation from the Python compatibility facade.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    #[serde(rename = "path")]
    RegistryPath,
    Read,
    ValidateWorkspace { workspace: Value },
    DefaultWorkspace,
    SetDefaultWorkspace { workspace: Value },
    ProjectRows { legacy: Vec<Value>, source: Option<String> },
    SaveWorkspace { project_path: String, workspace: Value },
    RepositoryRoot { path: String },
    LegacyProjectRows { notes_files: Vec<PathBuf> },
    RepositoryWorkspace { path: String, workspace: Value, clear: bool, notes_files: Vec<PathBuf> },
    ValidateProjects { projects: Value },
    ValidateColor { color: Value },
    CatalogSource { notes_files: Vec<PathBuf> },
    RegisterProject { path: String, name: Option<String>, color: Value, label: String, notes_files: Vec<PathBuf> },
    MergeProjects { before: Vec<Value>, after: Vec<Value>, legacy: Vec<Value>, source: Option<String> },
}

/// Locate the shared settings.
///
/// Parameters: none.
/// Returns: the settings path, which may not exist.
pub fn path() -> PathBuf {
    let set = |name: &str| env::var(name).ok().filter(|value| !value.is_empty());
    if let Some(configured) = set("ACC_PROJECTS_FILE") {
        return expand_home(&configured);
    }
    let root = set("XDG_CONFIG_HOME").map_or_else(|| expand_home("~/.config"), PathBuf::from);
    root.join("agent-command-center/projects.json")
}

/// Read one shared settings file.
///
/// Parameters: path - settings file.
/// Returns: the settings, empty before the first save, or why they are unusable.
fn read_from(path: &Path) -> Result<Map<String, Value>, String> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(Map::new()),
        Err(error) => return Err(error.to_string()),
    };
    match serde_json::from_str(&text).map_err(|error| error.to_string())? {
        Value::Object(document) => Ok(document),
        _ => Err("ACC project settings must be a JSON object".into()),
    }
}

/// Read the shared settings.
///
/// Parameters: none.
/// Returns: the settings, empty before the first save, or why they are unusable.
pub fn read() -> Result<Map<String, Value>, String> {
    read_from(&path())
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
    "workspace must be an integer from 1 through 10".into()
}

/// Validate one workspace JSON value without accepting booleans or floats.
///
/// Parameters: value - proposed workspace.
/// Returns: the valid number or the public error.
fn validate_workspace_value(value: &Value) -> Result<i64, String> {
    integer(Some(value)).and_then(workspace).ok_or_else(invalid_workspace)
}

/// Validate three exact integer color channels.
///
/// Parameters: value - proposed channels.
/// Returns: nothing or the public error.
fn validate_color_value(value: &Value) -> Result<(), String> {
    let valid = value.as_array().is_some_and(|channels| {
        channels.len() == 3 && channels.iter().all(|channel| {
            integer(Some(channel)).is_some_and(|channel| (0..=255).contains(&channel))
        })
    });
    if valid { Ok(()) } else { Err("color must contain three integer channels from 0 through 255".into()) }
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
        validate_color_value(&row["color"])?;
    }
    Ok(())
}

/// Validate a JSON catalog of any type.
///
/// Parameters: value - proposed catalog.
/// Returns: nothing or the public error.
fn validate_projects_value(value: &Value) -> Result<(), String> {
    let rows = value.as_array().ok_or("projects must be a list of at most 50 entries")?;
    validate(rows)
}

/// Combine the shared catalog and workspace choices with one document's projects.
///
/// Parameters: legacy - project records of a notes document; source - owning notes document.
/// Returns: the effective records, or why the shared settings are unusable.
pub fn project_rows(legacy: &[Value], source: Option<&str>) -> Result<Vec<Value>, String> {
    let document = read()?;
    let stored = document.get("notes_source");
    let stored_text = stored.and_then(Value::as_str);
    let same_source = match (source, stored_text) {
        (Some(source), Some(stored)) => physical(Path::new(source)) == physical(Path::new(stored)),
        (Some(_), None) => false,
        _ => true,
    };
    let use_shared = source.is_none() || stored.is_none() || stored.is_some_and(Value::is_null) || same_source;
    let mut rows = if use_shared {
        document.get("projects").cloned().unwrap_or_else(|| Value::Array(legacy.to_vec()))
    } else {
        Value::Array(legacy.to_vec())
    };
    if use_shared && document.get("projects").is_some() {
        let mut expanded = rows.as_array().cloned().ok_or("projects must be a list of at most 50 entries")?;
        validate(&expanded)?;
        if stored.is_some_and(|source| !source.is_null()) {
            let known: Vec<Value> = expanded.iter().map(|row| row["id"].clone()).collect();
            let removed: Vec<Value> = document.get("removed_projects").and_then(Value::as_array).cloned().unwrap_or_default();
            expanded.extend(legacy.iter().filter(|row| {
                let id = &row["id"];
                truthy(id) && !known.contains(id) && !removed.contains(id)
            }).cloned());
        }
        validate(&expanded)?;
        rows = Value::Array(expanded);
    }
    let overrides = document.get("workspace_overrides").and_then(Value::as_object);
    rows.as_array().cloned().unwrap_or_default().iter().map(|row| effective(row, legacy, overrides)).collect()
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
            let number = validate_workspace_value(choice)?;
            updated.insert("workspace".into(), number.into());
        }
    }
    Ok(Value::Object(updated))
}

/// Read the first available legacy project catalog.
///
/// Parameters: notes_files - ordered document candidates.
/// Returns: object rows from the first readable catalog, or an empty list.
fn legacy_project_rows(notes_files: &[PathBuf]) -> Vec<Value> {
    let explicit = env::var("KBW_NOTES_FILE").ok().filter(|value| !value.is_empty()).map(PathBuf::from);
    let candidates: Vec<PathBuf> = explicit.map_or_else(|| notes_files.to_vec(), |path| vec![path]);
    for path in candidates {
        let Ok(text) = fs::read_to_string(path) else { continue };
        let Ok(document) = serde_json::from_str::<Value>(&text) else { continue };
        if let Some(rows) = document.get("projects").and_then(Value::as_array) {
            return rows.iter().filter(|row| row.is_object()).cloned().collect();
        }
    }
    Vec::new()
}

/// Choose the notes document associated with catalog adoption.
///
/// Parameters: notes_files - ordered document candidates.
/// Returns: the first existing document, the first candidate for a fresh install, or None.
fn catalog_source(notes_files: &[PathBuf]) -> Option<String> {
    let explicit = env::var("KBW_NOTES_FILE").ok().filter(|value| !value.is_empty()).map(PathBuf::from);
    let candidates: Vec<PathBuf> = explicit.map_or_else(|| notes_files.to_vec(), |path| vec![path]);
    let path = candidates.iter().find(|path| path.is_file()).or_else(|| candidates.first())?;
    Some(physical(&expand_home(&path.to_string_lossy())).to_string_lossy().into_owned())
}

/// Answer one public registry operation.
///
/// Parameters: operation - decoded request.
/// Returns: the operation result or the public error.
pub fn answer(operation: &Operation) -> Result<Value, String> {
    Ok(match operation {
        Operation::RegistryPath => Value::String(path().to_string_lossy().into_owned()),
        Operation::Read => Value::Object(read()?),
        Operation::ValidateWorkspace { workspace } => json!(validate_workspace_value(workspace)?),
        Operation::DefaultWorkspace => json!(default_workspace()?),
        Operation::SetDefaultWorkspace { workspace } => {
            let number = validate_workspace_value(workspace)?;
            write::update(|document| {
                document.insert("default_workspace".into(), json!(number));
                Ok(())
            })?;
            json!(number)
        }
        Operation::ProjectRows { legacy, source } => Value::Array(project_rows(legacy, source.as_deref())?),
        Operation::SaveWorkspace { project_path, workspace } => {
            write::save_workspace(project_path, workspace)?;
            Value::Null
        }
        Operation::RepositoryRoot { path } => Value::String(write::git_root(path)?.to_string_lossy().into_owned()),
        Operation::LegacyProjectRows { notes_files } => Value::Array(legacy_project_rows(notes_files)),
        Operation::RepositoryWorkspace { path, workspace, clear, notes_files } => {
            Value::String(write::repository_workspace(path, workspace, *clear, notes_files)?)
        }
        Operation::ValidateProjects { projects } => {
            validate_projects_value(projects)?;
            Value::Null
        }
        Operation::ValidateColor { color } => {
            validate_color_value(color)?;
            Value::Null
        }
        Operation::CatalogSource { notes_files } => json!(catalog_source(notes_files)),
        Operation::RegisterProject { path, name, color, label, notes_files } => {
            write::register_project(path, name.as_deref(), color, label, notes_files)?
        }
        Operation::MergeProjects { before, after, legacy, source } => {
            Value::Array(merge::merge_projects(before, after, legacy, source.as_deref())?)
        }
    })
}
