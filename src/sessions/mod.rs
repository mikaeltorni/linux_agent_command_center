//! Operations on the ACC session registry.
//!
//! Reads never take the lock and never write. Changes run under the lock that
//! the Python code shares, and an unchanged registry is not rewritten.

pub mod boot;
pub mod edit;
mod goals;
pub mod observations;
pub mod picker;
mod pane;
mod shell;
mod session_context;
mod composer;
mod interrupt;
mod clients;
mod commands;
mod handoff;
mod transfer_plan;
mod transfer_ui;
pub mod retarget;
pub mod launch;
pub mod lifecycle;
pub mod recovery;
mod registration;
mod registry_ops;
pub mod restore;
mod restore_runtime;
pub mod rows;
pub mod titles;

use crate::clock;
use crate::state::registry::{self, text};
use crate::state::store;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use std::io;
use std::path::{Path, PathBuf};

type Row = Map<String, Value>;

/// One registry operation requested by a caller.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    RegistryProbe(registry_ops::Probe),
    Get { root: PathBuf, id: String },
    List { root: PathBuf },
    Claims(recovery::Scope),
    Candidate { scope: recovery::Scope, row: Row, candidate: String },
    Observe(observations::Sample),
    Picker(picker::Input),
    Canonical(observations::Label),
    Efforts(observations::Efforts),
    Retarget(retarget::Request),
    Rollback { root: PathBuf, id: String, original: Row, switched: Row, route_fields: Vec<String> },
    Hook { root: PathBuf, id: String, feature: String, runtime: String },
    Ownership { scope: recovery::Scope, runtime: String },
    Record { root: PathBuf, entry: Row },
    Touch { root: PathBuf, id: String },
    MarkSource { root: PathBuf, tmux: String },
    RestoreSource { root: PathBuf, receiver: String },
    Delete { root: PathBuf, id: String },
    Patch { root: PathBuf, patches: Vec<edit::Patch> },
    Bind { root: PathBuf, binding: edit::Binding },
}

/// Run one operation.
///
/// Parameters: operation - decoded request.
/// Returns: the JSON result, or a file error that left the registry unchanged.
pub fn run(operation: Operation) -> io::Result<Value> {
    eprintln!("operation=<redacted session>");
    let result = match operation {
        Operation::RegistryProbe(probe) => registry_ops::run(probe)?,
        Operation::Get { root, id } => get(&root, &id)?.map_or(Value::Null, Value::Object),
        Operation::List { root } => list(&root)?.into(),
        Operation::Observe(sample) => observations::record(sample)?,
        Operation::Picker(input) => picker::advance(input)?,
        Operation::Canonical(label) => label.canonical().into(),
        Operation::Efforts(batch) => observations::save(batch)?,
        Operation::Claims(scope) => json!(recovery::claims(scope)?),
        Operation::Candidate { scope, row, candidate } => recovery::candidate(scope, row, candidate)?,
        Operation::Retarget(request) => retarget::run(request)?,
        Operation::Rollback { root, id, original, switched, route_fields } => {
            change(&root, |rows| retarget::rollback(rows, &id, &original, &switched, &route_fields))?
        }
        Operation::Hook { root, id, feature, runtime } => registration::hook(&root, id, feature, runtime)?,
        Operation::Ownership { scope, runtime } => recovery::ownership(scope, runtime)?,
        Operation::Record { root, entry } => {
            let (entry, displaced) = record(&root, entry)?;
            json!({"entry": entry, "displaced": displaced})
        }
        Operation::Touch { root, id } => touch(&root, &id)?.map_or(Value::Null, Value::Object),
        Operation::MarkSource { root, tmux } => mark_source(&root, &tmux)?.into(),
        Operation::RestoreSource { root, receiver } => {
            change(&root, |all| {
                let restored = rows::restore_source(all, &receiver);
                (restored, restored)
            })?.into()
        }
        Operation::Patch { root, patches } => {
            change(&root, |all| edit::patch(all, patches))?.into_iter().map(Value::Object).collect()
        }
        Operation::Bind { root, binding } => {
            change(&root, |all| edit::bind(all, binding))?.map_or(Value::Null, Value::Object)
        }
        Operation::Delete { root, id } => {
            change(&root, |all| {
                let removed = rows::remove(all, &id);
                (removed, removed)
            })?.into()
        }
    };
    eprintln!("result=<redacted session>");
    Ok(result)
}

/// Change the rows under the registry lock.
///
/// Parameters: root - tracker state directory; edit - change that returns whether to save, and a result.
/// Returns: the result of the change, or the file error.
fn change<T>(root: &Path, edit: impl FnOnce(&mut Row) -> (bool, T)) -> io::Result<T> {
    let (path, lock) = registry::paths(root);
    let mut result = None;
    store::update(&path, &lock, |document| {
        if !document.get("sessions").is_some_and(Value::is_object) {
            document.insert("sessions".into(), Row::new().into());
        }
        let rows = document["sessions"].as_object_mut().expect("set above");
        let (save, value) = edit(rows);
        result = Some(value);
        save
    })?;
    Ok(result.expect("the store runs the change once"))
}

/// Read one session with current variable names.
///
/// Parameters: root - tracker state directory; id - ACC session ID.
/// Returns: the row, None when absent, or the read error.
pub fn get(root: &Path, id: &str) -> io::Result<Option<Row>> {
    let mut row = registry::get(root, id)?;
    if let Some(row) = &mut row {
        rows::normalize(row);
    }
    Ok(row)
}

/// Read every session, last opened first.
///
/// Parameters: root - tracker state directory.
/// Returns: the rows, or the read error.
pub fn list(root: &Path) -> io::Result<Vec<Value>> {
    eprintln!("root={}", root.display());
    let mut found: Vec<Row> = registry::sessions(root)?
        .into_iter()
        .filter_map(|(_, row)| match row {
            Value::Object(row) => Some(row),
            _ => None,
        })
        .collect();
    found.iter_mut().for_each(rows::normalize);
    // A stable sort on the reversed order keeps the tie order of Python's reverse sort.
    found.sort_by(|a, b| opened(b).cmp(opened(a)));
    let result = found.into_iter().map(Value::Object).collect();
    eprintln!("result=<redacted sessions>");
    Ok(result)
}

/// Read when a session was last opened.
///
/// Parameters: row - registry row.
/// Returns: the ISO time text, empty when missing.
fn opened(row: &Row) -> &str {
    row.get("last_opened_at").and_then(Value::as_str).unwrap_or("")
}

/// Create or replace the row of a wrapped launch.
///
/// A Phrase Automation note belongs to one session. Older rows stay as history
/// but lose their link to the note.
///
/// Parameters: root - tracker state directory; entry - launch fields, with an optional ID.
/// Returns: the saved row and the sessions that lost the note.
pub fn record(root: &Path, mut entry: Row) -> io::Result<(Row, Vec<String>)> {
    eprintln!("root={} entry=<redacted>", root.display());
    registration::normalize(&mut entry);
    if text(&entry, "id").is_empty() {
        let id = std::fs::read_to_string("/proc/sys/kernel/random/uuid")?;
        entry.insert("id".into(), id.trim().replace('-', "").into());
    }
    let id = text(&entry, "id").to_owned();
    let now = clock::iso_micros(clock::now_micros());
    let receiver = !rows::launch_text(&entry, rows::SOURCE_TMUX).is_empty();
    let tags: &[&str] = if receiver { &[rows::RECEIVER_TAG] } else { &[] };
    entry.insert("created_at".into(), now.clone().into());
    entry.insert("last_opened_at".into(), now.into());
    entry.insert("session_tags".into(), json!(tags));
    let note = rows::launch_text(&entry, rows::NOTE_ID).to_owned();
    let displaced = change(root, |all| {
        let displaced = rows::unlink_note(all, &id, &note);
        rows::attach_source(all, &mut entry);
        all.insert(id.clone(), entry.clone().into());
        (true, displaced)
    })?;
    eprintln!("entry=<redacted> displaced={displaced:?}");
    Ok((entry, displaced))
}

/// Set the last-opened time of a session to now.
///
/// Parameters: root - tracker state directory; id - ACC session ID.
/// Returns: the changed row, or None when absent.
pub fn touch(root: &Path, id: &str) -> io::Result<Option<Row>> {
    change(root, |all| {
        let Some(row) = all.get_mut(id).and_then(Value::as_object_mut) else { return (false, None) };
        row.insert("last_opened_at".into(), clock::iso_micros(clock::now_micros()).into());
        (true, Some(row.clone()))
    })
}

/// Tag the source of a transfer once its receiver runs.
///
/// Parameters: root - tracker state directory; tmux - exact tmux name of the source.
/// Returns: whether the source row exists.
pub fn mark_source(root: &Path, tmux: &str) -> io::Result<bool> {
    if tmux.is_empty() {
        return Ok(false);
    }
    change(root, |all| {
        let source = all.values_mut().filter_map(Value::as_object_mut).find(|row| text(row, "tmux_name") == tmux);
        source.map_or((false, false), |row| (rows::tag_source(row), true))
    })
}
