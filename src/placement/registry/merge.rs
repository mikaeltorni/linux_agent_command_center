//! Concurrent three-way catalog merges for the shared registry.

use super::write::update;
use super::{project_rows, validate};
use crate::placement::resolve::{expand_home, physical};
use serde_json::{Map, Value};
use std::path::Path;

/// Index project rows by their stable IDs.
///
/// Parameters: rows - project records.
/// Returns: records keyed by ID in their original order.
fn rows_by_id(rows: &[Value]) -> Map<String, Value> {
    rows.iter().map(|row| (row["id"].as_str().unwrap_or_default().to_owned(), row.clone())).collect()
}

/// Merge requested edits with the latest records without replacing concurrent fields.
///
/// Parameters: current - latest records; before - original snapshot; after - requested records.
/// Returns: merged records in the requested order.
fn merge_changes(current: &[Value], before: &[Value], after: &[Value]) -> Result<Vec<Value>, String> {
    let original = rows_by_id(before);
    let desired = rows_by_id(after);
    let mut merged = rows_by_id(current);
    for (id, old) in &original {
        if !desired.contains_key(id) {
            if merged.get(id).is_some_and(|latest| latest != old) {
                return Err("project changed concurrently; reopen the project menu".into());
            }
            merged.remove(id);
        }
    }
    for (id, new) in &desired {
        let Some(old) = original.get(id) else {
            if merged.get(id).is_some_and(|latest| latest != new) {
                return Err("project id changed concurrently".into());
            }
            merged.insert(id.clone(), new.clone());
            continue;
        };
        if !merged.contains_key(id) {
            if new != old {
                return Err("project was removed concurrently".into());
            }
            continue;
        }
        let old_fields = old.as_object().ok_or_else(|| "projects require unique stable ids".to_string())?;
        let new_fields = new.as_object().ok_or_else(|| "projects require unique stable ids".to_string())?;
        let latest = merged.get_mut(id).and_then(Value::as_object_mut)
            .ok_or_else(|| "projects require unique stable ids".to_string())?;
        let mut fields: Vec<String> = old_fields.keys().cloned().collect();
        for key in new_fields.keys() {
            if !old_fields.contains_key(key) {
                fields.push(key.clone());
            }
        }
        for field in fields {
            let previous = old_fields.get(&field);
            let requested = new_fields.get(&field);
            if previous == requested {
                continue;
            }
            let latest_value = latest.get(&field);
            if latest_value != previous && latest_value != requested {
                return Err("project changed concurrently; reopen the project menu".into());
            }
            if let Some(requested) = requested {
                latest.insert(field, requested.clone());
            } else {
                latest.remove(&field);
            }
        }
    }
    let ids = |rows: &[Value]| rows.iter().map(|row| row["id"].as_str().unwrap_or_default().to_owned()).collect::<Vec<_>>();
    let before_order = ids(before);
    let after_order = ids(after);
    let mut order = if before_order != after_order { after_order } else { ids(current) };
    for id in merged.keys() {
        if !order.contains(id) {
            order.push(id.clone());
        }
    }
    let result: Vec<Value> = order.iter().filter_map(|id| merged.get(id).cloned()).collect();
    validate(&result)?;
    Ok(result)
}

/// Tell whether a source is unrelated to the document's stored notes owner.
///
/// Parameters: source - requesting notes document; stored - document's stored owner.
/// Returns: true only when both are present and resolve to different paths.
fn different_source(source: Option<&str>, stored: Option<&Value>) -> bool {
    let (Some(source), Some(stored)) = (source, stored) else { return false };
    if stored.is_null() {
        return false;
    }
    let Some(stored) = stored.as_str() else { return true };
    physical(Path::new(source)) != physical(Path::new(stored))
}

/// Persist one interface's catalog changes while preserving concurrent edits.
///
/// Parameters: before - original effective records; after - edited records; legacy - compatibility baseline;
///     source - owning notes document or None for ACC.
/// Returns: the merged effective records.
pub(super) fn merge_projects(before: &[Value], after: &[Value], legacy: &[Value], source: Option<&str>) -> Result<Vec<Value>, String> {
    validate(after)?;
    if before == after {
        return Ok(after.to_vec());
    }
    let document = update(|document| {
        if different_source(source, document.get("notes_source")) {
            return Ok(());
        }
        let current = project_rows(legacy, None)?;
        let result = merge_changes(&current, before, after)?;
        let by_id = rows_by_id(&result);
        let overrides = document.entry("workspace_overrides").or_insert_with(|| Value::Object(Map::new()))
            .as_object_mut().ok_or_else(|| "workspace_overrides must be an object".to_string())?;
        for old in before {
            let previous = old.get("path").and_then(Value::as_str).unwrap_or_default();
            let replacement = by_id.get(old["id"].as_str().unwrap_or_default())
                .and_then(|row| row.get("path")).and_then(Value::as_str).unwrap_or_default();
            if !previous.is_empty() && previous != replacement {
                let key = physical(&expand_home(previous)).to_string_lossy().into_owned();
                if let Some(workspace) = overrides.remove(&key) {
                    if !replacement.is_empty() {
                        let replacement = physical(&expand_home(replacement)).to_string_lossy().into_owned();
                        overrides.insert(replacement, workspace);
                    }
                }
            }
        }
        document.insert("projects".into(), Value::Array(result));
        let mut removed: Vec<Value> = document.get("removed_projects").and_then(Value::as_array).cloned().unwrap_or_default();
        for row in before {
            let id = &row["id"];
            if !by_id.contains_key(id.as_str().unwrap_or_default()) && !removed.contains(id) {
                removed.push(id.clone());
            }
        }
        removed.retain(|id| !after.iter().any(|row| row["id"] == *id));
        removed.sort_by(|left, right| left.as_str().unwrap_or_default().cmp(right.as_str().unwrap_or_default()));
        document.insert("removed_projects".into(), Value::Array(removed));
        document.entry("notes_source").or_insert_with(|| source.map_or(Value::Null, |source| Value::String(source.into())));
        Ok(())
    })?;
    if different_source(source, document.get("notes_source")) {
        return Ok(after.to_vec());
    }
    let rows = document.get("projects").cloned().unwrap_or_else(|| Value::Array(after.to_vec()));
    let legacy = rows.as_array().cloned().unwrap_or_default();
    project_rows(&legacy, source)
}
