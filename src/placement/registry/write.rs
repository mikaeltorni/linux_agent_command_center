//! Locked writes, registration and workspace mutation for the shared registry.

use super::{catalog_source, default_workspace, legacy_project_rows, path, project_rows, read_from, validate, validate_color_value, validate_workspace_value};
use crate::placement::resolve::{expand_home, physical, repository_root};
use crate::{atomic_file, pyjson, state};
use serde_json::{Map, Value};
use std::fs;
use std::path::{Path, PathBuf};

/// Return the lock companion of a registry file.
///
/// Parameters: path - registry file.
/// Returns: the lock path shared with Python.
fn lock_path(path: &Path) -> PathBuf {
    match path.extension() {
        Some(extension) => path.with_extension(format!("{}.lock", extension.to_string_lossy())),
        None => path.with_extension("lock"),
    }
}

/// Change and atomically replace the registry while holding its cross-process lock.
///
/// Parameters: change - mutation of the latest document.
/// Returns: the saved document or the first error; failures leave the old file in place.
pub(super) fn update(change: impl FnOnce(&mut Map<String, Value>) -> Result<(), String>) -> Result<Map<String, Value>, String> {
    let path = path();
    let _lock = state::store::lock(&lock_path(&path)).map_err(|error| error.to_string())?;
    let mut document = read_from(&path)?;
    change(&mut document)?;
    let text = pyjson::dumps(&Value::Object(document.clone()), Some(2), false) + "\n";
    atomic_file::write(&path, &text, 0o600).map_err(|error| error.to_string())?;
    eprintln!("registry::write::update path={} bytes={}", path.display(), text.len());
    Ok(document)
}

/// Resolve a project row's path like Python's expanduser().resolve().
///
/// Parameters: row - project record.
/// Returns: its physical path when nonempty text is recorded.
pub(super) fn row_path(row: &Value) -> Option<PathBuf> {
    row.get("path").and_then(Value::as_str).filter(|path| !path.is_empty()).map(|path| physical(&expand_home(path)))
}

/// Resolve a Git checkout or return the public error.
///
/// Parameters: path - directory within a repository.
/// Returns: the primary checkout or the public error.
pub(super) fn git_root(path: &str) -> Result<PathBuf, String> {
    repository_root(Path::new(path)).ok_or_else(|| "current directory is not inside a Git repository".into())
}

/// Save or clear one repository's workspace override.
///
/// Parameters: project_path - repository path; workspace - assignment or null.
/// Returns: nothing or the first validation/write error.
pub(super) fn save_workspace(project_path: &str, workspace: &Value) -> Result<(), String> {
    if !workspace.is_null() {
        validate_workspace_value(workspace)?;
    }
    let root = physical(&expand_home(project_path));
    update(|document| {
        let overrides = document.entry("workspace_overrides").or_insert_with(|| Value::Object(Map::new()))
            .as_object_mut().ok_or_else(|| "workspace_overrides must be an object".to_string())?;
        overrides.insert(root.to_string_lossy().into_owned(), workspace.clone());
        Ok(())
    })?;
    Ok(())
}

/// Read or change one registered repository's workspace.
///
/// Parameters: path - current directory; workspace - requested assignment or null; clear - inherit default;
///     notes_files - legacy catalog candidates.
/// Returns: the public workspace report.
pub(super) fn repository_workspace(path: &str, workspace: &Value, clear: bool, notes_files: &[PathBuf]) -> Result<String, String> {
    if !workspace.is_null() {
        validate_workspace_value(workspace)?;
    }
    let root = git_root(path)?;
    let root_text = root.to_string_lossy().into_owned();
    let legacy = legacy_project_rows(notes_files);
    let projects = project_rows(&legacy, None)?;
    let project = projects.iter().find(|row| row_path(row).as_ref() == Some(&root))
        .ok_or_else(|| "repository is not registered; run acc projects add first".to_string())?;
    let mut assigned = project.get("workspace").cloned().unwrap_or(Value::Null);
    if clear || !workspace.is_null() {
        assigned = if clear { Value::Null } else { workspace.clone() };
        save_workspace(&root_text, &assigned)?;
    }
    let effective = if assigned.is_null() {
        default_workspace()?.map_or_else(|| "None".into(), |number| number.to_string())
    } else {
        match &assigned {
            Value::String(text) => text.clone(),
            Value::Bool(flag) => if *flag { "True".into() } else { "False".into() },
            _ => assigned.to_string(),
        }
    };
    let suffix = if assigned.is_null() { " (default)" } else { "" };
    Ok(format!("workspace={effective}{suffix}\nproject={root_text}"))
}

/// Register a repository while preserving legacy identities and unknown metadata.
///
/// Parameters: path - repository or subdirectory; name - optional display name; color - RGB channels;
///     label - short display tag; notes_files - compatibility catalog candidates.
/// Returns: the new or existing project record.
pub(super) fn register_project(path: &str, name: Option<&str>, color: &Value, label: &str, notes_files: &[PathBuf]) -> Result<Value, String> {
    let root = git_root(path)?;
    validate_color_value(color)?;
    let default_name = root.file_name().unwrap_or_default().to_string_lossy().into_owned();
    let normalized = name.unwrap_or(&default_name).split_whitespace().collect::<Vec<_>>().join(" ");
    if normalized.is_empty() {
        return Err("project name must not be blank".into());
    }
    let legacy = legacy_project_rows(notes_files);
    let source = catalog_source(notes_files);
    let id = fs::read_to_string("/proc/sys/kernel/random/uuid").map_err(|error| error.to_string())?;
    let mut entry = Map::new();
    entry.insert("id".into(), Value::String(id.trim().into()));
    entry.insert("name".into(), Value::String(normalized));
    entry.insert("color".into(), color.clone());
    entry.insert("path".into(), Value::String(root.to_string_lossy().into_owned()));
    if !label.trim().is_empty() {
        entry.insert("label".into(), Value::String(label.split_whitespace().collect::<Vec<_>>().join(" ")));
    }
    let entry = Value::Object(entry);
    let document = update(|document| {
        let mut projects = project_rows(&legacy, None)?;
        validate(&projects)?;
        let existing = projects.iter().any(|row| row_path(row).as_ref() == Some(&root));
        if !existing {
            if projects.len() >= 50 {
                return Err("project catalog is full (50 projects)".into());
            }
            projects.push(entry.clone());
        }
        document.insert("projects".into(), Value::Array(projects));
        document.entry("notes_source").or_insert_with(|| source.clone().map_or(Value::Null, Value::String));
        Ok(())
    })?;
    document.get("projects").and_then(Value::as_array).into_iter().flatten()
        .find(|row| row_path(row).as_ref() == Some(&root)).cloned()
        .ok_or_else(|| "registered project could not be read back".into())
}
