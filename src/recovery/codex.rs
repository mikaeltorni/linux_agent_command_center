//! The reasoning effort last applied in a Codex transcript.

use super::is_uuid;
use crate::clock;
use crate::worktree::records::each_line;
use memchr::memmem;
use serde_json::Value;
use std::path::Path;

const EFFORTS: [&str; 9] = ["default", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"];

/// Read the newest effort setting.
///
/// Parameters: path - transcript; session - conversation ID that must own it.
/// Returns: when it was applied, in seconds, and the effort; None without one.
pub fn effort(path: &Path, session: &str) -> Option<(f64, String)> {
    if !is_uuid(session) {
        return None;
    }
    let mut first = true;
    let mut owned = false;
    let mut newest = None;
    // Settings read before a failure are still valid.
    let _ = each_line(path, false, |line| {
        if first {
            first = false;
            owned = serde_json::from_slice::<Value>(line).is_ok_and(|meta| {
                meta["type"] == "session_meta" && meta["payload"]["id"] == session
            });
        } else if owned && memmem::find(line, b"\"thread_settings_applied\"").is_some() {
            newest = serde_json::from_slice(line).ok().and_then(|event| applied(&event, session)).or(newest.take());
        }
    });
    newest
}

/// Read one settings event.
///
/// Parameters: event - transcript record; session - conversation ID.
/// Returns: its time and effort, or None for another record.
fn applied(event: &Value, session: &str) -> Option<(f64, String)> {
    let payload = &event["payload"];
    if event["type"] != "event_msg" || payload["type"] != "thread_settings_applied" || payload["thread_id"] != session {
        return None;
    }
    let effort = match payload["thread_settings"].get("reasoning_effort")? {
        Value::Null => "default",
        Value::String(name) if name == "none" => "default",
        other => EFFORTS.into_iter().find(|name| other == name)?,
    };
    let time = event["timestamp"].as_str()?;
    let (_, clock_part) = time.split_once(['T', ' '])?;
    // A time without a zone cannot be compared with other events.
    clock_part.contains(['Z', '+', '-']).then_some(())?;
    Some((clock::parse_iso(time)? as f64 / 1e6, effort.into()))
}
