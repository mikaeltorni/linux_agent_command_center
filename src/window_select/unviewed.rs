//! Finds finished tasks whose result has not been viewed.
//!
//! The rules match the taskbar's own: a completion is identified by its time.
//! The taskbar owns `model-status-unread.json`. This module writes only
//! `window-cycle-viewed.json`, which covers the seconds until the taskbar has
//! noticed that a window was opened.

use super::index::Window;
use crate::{atomic_file, clock, pyjson};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::Path;

const VIEWED_FILE: &str = "window-cycle-viewed.json";
/// Age up to which a completion without a saved state counts as new.
const NEW_SECONDS: f64 = 30.0;

/// A terminal with an unviewed result.
#[derive(Debug)]
pub struct Task<'a> {
    pub window: &'a Window,
    /// Session, terminal or tracker key that identifies the agent.
    key: String,
    /// Completion time, empty in states without one.
    completed: String,
}

/// Read a JSON file.
///
/// Parameters: path - file; missing - value when it does not exist.
/// Returns: the document, or null when it is unreadable.
fn read(path: &Path, missing: Value) -> Value {
    match std::fs::read(path) {
        Ok(text) => serde_json::from_slice(&text).unwrap_or_default(),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => missing,
        Err(_) => Value::Null,
    }
}

/// Read the first field that has text.
///
/// Parameters: row - JSON object; names - fields in order of preference.
/// Returns: the text, or "" when every field is empty.
fn text<'a>(row: &'a Value, names: &[&str]) -> &'a str {
    names.iter().filter_map(|name| row.get(name)?.as_str()).find(|value| !value.is_empty()).unwrap_or("")
}

/// Read a completion time.
///
/// Parameters: value - ISO time.
/// Returns: epoch seconds, or None for other text.
fn seconds(value: &str) -> Option<f64> {
    clock::parse_iso(value).map(|micros| micros as f64 / 1e6)
}

/// Decide whether an agent's completion is still unread.
///
/// Parameters: agent - taskbar row of a finished agent; previous - its saved taskbar state, or null;
///   now - epoch seconds.
/// Returns: the completion time, "" when it is unread but has none, or None when it is read or invalid.
fn unread_completion(agent: &Value, previous: &Value, now: f64) -> Option<String> {
    let is = |name: &str| previous.get(name).and_then(Value::as_bool);
    let saved = text(previous, &["completedAt"]);
    if agent.get("ready_completed_at").is_none() {
        let completed = text(agent, &["last_worked_at"]);
        let same = text(previous, &["phase"]) == "DONE"
            && (completed.is_empty() || saved.is_empty() || saved == completed);
        return (!same || is("unread") == Some(true)).then(|| completed.to_string());
    }
    let completed = text(agent, &["ready_completed_at"]);
    let at = seconds(completed)?;
    let saved_at = seconds(saved);
    let confirmed = is("confirmed") == Some(true);
    if at > now + 1.0 || (confirmed && saved_at.is_some_and(|saved_at| at < saved_at)) {
        return None;
    }
    let unread = if saved == completed && (confirmed || is("unread") == Some(false)) {
        is("unread") == Some(true)
    } else if confirmed && !saved.is_empty() {
        saved_at.is_some_and(|saved_at| at > saved_at)
    } else {
        now - at <= NEW_SECONDS
    };
    unread.then(|| completed.to_string())
}

/// List the terminals whose finished task has not been viewed.
///
/// Parameters: folder - state folder; windows - published windows; active - focused X11 window;
///   now - epoch seconds.
/// Returns: the tasks, none when a state file is damaged.
pub fn tasks<'a>(folder: &Path, windows: &'a [Window], active: Option<i64>, now: f64) -> Vec<Task<'a>> {
    let snapshot = read(&folder.join("agent_status_snapshot.json"), Value::Null);
    let taskbar = read(&folder.join("model_status_bar.json"), Value::Null);
    let saved = read(&folder.join("model-status-unread.json"), json!([]));
    let viewed = read(&folder.join(VIEWED_FILE), json!({}));
    let (Some(entries), Some(providers), Some(saved), Some(viewed)) =
        (snapshot["entries"].as_array(), taskbar["providers"].as_array(), saved.as_array(), viewed.as_object())
    else {
        eprintln!("unviewed::tasks unusable state files");
        return Vec::new();
    };
    let by_note: HashMap<&str, &Value> =
        entries.iter().map(|row| (text(row, &["note_id", "tmux_name", "key"]), row)).collect();
    let by_key: HashMap<&str, &Value> = providers
        .iter()
        .filter_map(|provider| provider["agents"].as_array())
        .flatten()
        .map(|agent| (text(agent, &["key"]), agent))
        .collect();
    let states: HashMap<&str, &Value> = saved
        .iter()
        .filter_map(|row| match row.as_array()?.as_slice() {
            [key, state] if state.is_object() => Some((key.as_str()?, state)),
            _ => None,
        })
        .collect();
    let finished = |row: &Value| text(row, &["phase"]).eq_ignore_ascii_case("DONE");
    let task = |window: &'a Window| {
        if window.id == 0 || Some(window.id) == active || window.desktop.is_none_or(|desktop| desktop < 0) {
            return None;
        }
        let entry = by_note.get(window.note_id.as_str()).filter(|_| !window.note_id.is_empty())?;
        let agent = by_key.get(text(entry, &["key"])).filter(|agent| !text(agent, &["key"]).is_empty())?;
        if !finished(entry) || !finished(agent) || agent["tmux_name"] != entry["tmux_name"] {
            return None;
        }
        let key = text(agent, &["session_id", "tmux_name", "key"]);
        let completed = unread_completion(agent, states.get(key).copied().unwrap_or(&Value::Null), now)?;
        let opened = !completed.is_empty() && viewed.get(key).and_then(Value::as_str) == Some(&completed);
        (!opened).then(|| Task { window, key: key.to_string(), completed })
    };
    let tasks: Vec<Task> = windows.iter().filter_map(task).collect();
    eprintln!("unviewed::tasks windows={} pending={}", windows.len(), tasks.len());
    tasks
}

/// Choose the task to open next.
///
/// Parameters: tasks - unviewed tasks; desktop - current workspace.
/// Returns: the lowest number here, else on the next workspace that has one, wrapping around.
pub fn next<'a>(tasks: &'a [Task<'a>], desktop: i64) -> Option<&'a Task<'a>> {
    tasks.iter().min_by_key(|task| {
        let own = task.window.desktop.unwrap_or(desktop);
        (own < desktop, own, task.window.number, task.window.id)
    })
}

/// Remember that a task was opened, until the taskbar has noticed it.
///
/// Parameters: folder - state folder; task - opened task.
/// Returns: None. States without a completion time rely on the taskbar alone.
pub fn remember(folder: &Path, task: &Task) {
    if task.completed.is_empty() {
        return;
    }
    let path = folder.join(VIEWED_FILE);
    let Value::Object(mut viewed) = read(&path, Value::Object(Map::new())) else { return };
    viewed.insert(task.key.clone(), task.completed.clone().into());
    if let Err(error) = atomic_file::write(&path, &pyjson::dumps(&Value::Object(viewed), None, true), 0o600) {
        eprintln!("unviewed::remember error={error}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const READY: &str = "2026-10-08T13:59:00+00:00";
    const OLDER: &str = "2026-10-08T08:59:29.037679+00:00";

    /// Decide about a completion some seconds after READY.
    ///
    /// Parameters: ready - completion time; previous - saved state; age - seconds since READY.
    /// Returns: whether it is unread.
    fn unread(ready: &str, previous: Value, age: f64) -> bool {
        let agent = json!({"ready_completed_at": ready, "last_worked_at": "2026-10-08T14:00:00+00:00"});
        unread_completion(&agent, &previous, seconds(READY).unwrap() + age).is_some()
    }

    /// Without a confirmed state only a completion of the last 30 seconds is new.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn unconfirmed_completions_expire() {
        for previous in [Value::Null, json!({"unread": false, "completedAt": OLDER})] {
            let found = [-2.0, -1.0, 0.0, 30.0, 30.1].map(|age| unread(READY, previous.clone(), age));
            assert_eq!(found, [false, true, true, true, false]);
        }
        assert!(["", "not-a-time"].iter().all(|ready| !unread(ready, Value::Null, 0.0)));
    }

    /// A confirmed state decides at any age, and only a later completion rearms it.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn confirmed_completions_keep_their_state() {
        let state = |unread: bool, at: &str| json!({"unread": unread, "confirmed": true, "completedAt": at});
        assert!(unread(READY, state(true, READY), 9e4));
        assert!(!unread(READY, state(false, READY), 1.0));
        assert!(unread(READY, state(false, OLDER), 9e4));
        assert!(!unread(OLDER, state(true, READY), 1.0));
    }

    /// States without a confirmed time follow the saved phase.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn older_states_follow_the_phase() {
        let agent = json!({"last_worked_at": READY});
        let decide = |previous: Value| unread_completion(&agent, &previous, 0.0).is_some();
        assert!(decide(Value::Null));
        assert!(!decide(json!({"phase": "DONE", "unread": false, "completedAt": READY})));
        assert!(decide(json!({"phase": "DONE", "unread": true, "completedAt": READY})));
        assert!(decide(json!({"phase": "DONE", "unread": false, "completedAt": OLDER})));
    }
}
