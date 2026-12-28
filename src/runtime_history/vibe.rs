//! Turns in saved Vibe sessions, with the waits from their journals.

use super::{active_segments, timestamp, truthy, Span, Wait};
use crate::worktree::records;
use memchr::memmem::Finder;
use serde_json::Value;
use std::collections::HashMap;
use std::io;
use std::path::{Path, PathBuf};

/// Tell whether a saved projection belongs to a subagent session.
///
/// Parameters: data - decoded projection-state document.
/// Returns: true only for an object session with a truthy parent ID.
pub fn projection_is_subagent(data: &Value) -> bool {
    eprintln!("vibe::projection_is_subagent data_type={}", if data.is_object() { "object" } else { "other" });
    let session = data.as_object().and_then(|root| root.get("snapshot"))
        .and_then(Value::as_object).and_then(|snapshot| snapshot.get("session"))
        .and_then(Value::as_object);
    let result = session.is_some_and(|row| row.get("parentSessionId").is_some_and(truthy));
    eprintln!("result={result}");
    result
}

/// Read the finished turns of a session, including subagent sessions.
///
/// Parameters: path - saved session; journals - its journals in order.
/// Returns: the active periods for this session.
pub fn spans(path: &Path, journals: &[PathBuf]) -> io::Result<Vec<Span>> {
    eprintln!("path={path:?} journals_len={}", journals.len());
    let data: Value = serde_json::from_slice(&std::fs::read(path)?)?;
    if !data.is_object() {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "the session is not an object"));
    }
    let Some(outcomes) = data["session_api"]["turn_outcomes"].as_object().filter(|turns| !turns.is_empty()) else {
        eprintln!("result=0");
        return Ok(Vec::new());
    };
    let mut waits = waits(journals)?;
    let mut spans = Vec::new();
    for (key, turn) in outcomes {
        if let (Some(start), Some(end)) = (timestamp(&turn["startedAt"]), timestamp(&turn["completedAt"])) {
            let waiting = waits.remove(key).unwrap_or_default();
            spans.extend(active_segments(&format!("vibe:{key}"), start, end, waiting));
        }
    }
    eprintln!("result={}", spans.len());
    Ok(spans)
}

/// Cut the waits for answers out of one known turn.
///
/// Parameters: turn - turn ID; start - turn start; end - turn end; journals - session journals in order.
/// Returns: the active periods, or why a journal is unreadable.
pub fn turn_spans(turn: &str, start: f64, end: f64, journals: &[PathBuf]) -> io::Result<Vec<Span>> {
    let waiting = waits(journals)?.remove(turn).unwrap_or_default();
    Ok(active_segments(turn, start, end, waiting))
}

/// Read when each turn waited for an answer. A wait ends when the agent continues.
///
/// Parameters: journals - session journals in order.
/// Returns: the waits by turn; an open wait has no end.
fn waits(journals: &[PathBuf]) -> io::Result<HashMap<String, Vec<Wait>>> {
    let markers = ["\"callback_registered\"", "\"callback_resolved\""].map(Finder::new);
    let input = Finder::new("\"core_input\"");
    let mut pending: HashMap<String, (String, f64)> = HashMap::new();
    let mut resolved: Vec<(String, f64)> = Vec::new();
    let mut waits: HashMap<String, Vec<Wait>> = HashMap::new();
    for path in journals {
        records::each_line(path, false, |line| {
            let has = |finder: &Finder| finder.find(line).is_some();
            if !(markers.iter().any(has) || !resolved.is_empty() && has(&input)) {
                return;
            }
            let Ok(row) = serde_json::from_slice::<Value>(line) else { return };
            let payload = &row["payload"];
            let callback = payload["callback_id"].as_str();
            match row["type"].as_str() {
                Some("callback_registered") if payload["kind"] == "user_input" => {
                    let route = &payload["routing"];
                    if let (Some(at), Some(callback), Some(turn)) =
                        (timestamp(&route["createdAt"]), callback, route["turnId"].as_str())
                    {
                        pending.insert(callback.to_owned(), (turn.to_owned(), at));
                    }
                }
                Some("callback_resolved") => {
                    resolved.extend(callback.and_then(|callback| pending.remove(callback)));
                }
                Some("core_input") => {
                    if let Some(at) = timestamp(&payload["input"]["determinism"]["time_unix_ms"]) {
                        for (turn, start) in resolved.drain(..) {
                            waits.entry(turn).or_default().push((start, at));
                        }
                    }
                }
                _ => {}
            }
        })?;
    }
    for (turn, start) in pending.into_values().chain(resolved) {
        waits.entry(turn).or_default().push((start, f64::INFINITY));
    }
    Ok(waits)
}
