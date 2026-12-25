//! Turns in histories that record changes of state: Grok and Antigravity.

use super::{active_segments, stem, text, timestamp, Span, Wait};
use crate::worktree::records;
use memchr::memmem::Finder;
use serde_json::Value;
use std::io;
use std::path::Path;

/// Grok phases in which the agent waits.
const INACTIVE: [&str; 5] =
    ["permission_prompt", "user_input", "waiting_for_user", "rate_limited", "rate_limit_wait"];

/// Read finished Grok turns without the waits for permission.
///
/// Parameters: path - event file of a session.
/// Returns: the active periods, or why the file is unreadable.
pub fn grok(path: &Path) -> io::Result<Vec<Span>> {
    let markers = ["\"turn_started\"", "\"turn_ended\"", "\"phase_changed\""].map(Finder::new);
    let mut turn: Option<(String, f64)> = None;
    let mut pause = None;
    let mut waits: Vec<Wait> = Vec::new();
    let mut spans = Vec::new();
    records::each_line(path, false, |line| {
        if !markers.iter().any(|finder| finder.find(line).is_some()) {
            return;
        }
        let Ok(row) = serde_json::from_slice::<Value>(line) else { return };
        let Some(at) = timestamp(&row["ts"]) else { return };
        match row["type"].as_str() {
            Some("turn_started") => {
                let session = text(&row["session_id"]).unwrap_or_else(|| {
                    let folder = path.parent().and_then(Path::file_name).unwrap_or_default();
                    folder.to_string_lossy().into_owned()
                });
                turn = Some((format!("grok:{session}:{at:?}"), at));
                pause = None;
                waits.clear();
            }
            Some("phase_changed") if turn.is_some() => {
                if row["phase"].as_str().is_some_and(|phase| INACTIVE.contains(&phase)) {
                    pause.get_or_insert(at);
                } else {
                    waits.extend(pause.take().map(|since| (since, at)));
                }
            }
            Some("turn_ended") => {
                let Some((identity, start)) = turn.take() else { return };
                waits.extend(pause.take().map(|since| (since, at)));
                spans.extend(active_segments(&identity, start, at, std::mem::take(&mut waits)));
            }
            _ => {}
        }
    })?;
    Ok(spans)
}

/// Read finished working periods from the states ACC saved for an Antigravity conversation.
///
/// Parameters: path - status journal.
/// Returns: the active periods, or why the file is unreadable.
pub fn antigravity(path: &Path) -> io::Result<Vec<Span>> {
    let marker = Finder::new("\"state\"");
    let mut start = None;
    let mut launch = Value::Null;
    let mut spans = Vec::new();
    records::each_line(path, false, |line| {
        if marker.find(line).is_none() {
            return;
        }
        let Ok(mut row) = serde_json::from_slice::<Value>(line) else { return };
        if !row.is_object() {
            return;
        }
        let Some(at) = timestamp(&row["at"]) else { return };
        if row["launch"] != launch {
            start = None;
            launch = row["launch"].take();
        }
        if matches!(row["state"].as_str(), Some("working" | "tool_use")) {
            start.get_or_insert(at);
        } else if let Some(start) = start.take().filter(|start| at > *start) {
            spans.push((format!("antigravity:{}", stem(path)), start, at));
        }
    })?;
    Ok(spans)
}
