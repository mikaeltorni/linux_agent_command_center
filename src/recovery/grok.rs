//! The last turn in a Grok event log.

use super::{is_uuid, nanoseconds, State, UNKNOWN};
use crate::worktree::records::each_line;
use memchr::memmem;
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};

const MARKERS: [&[u8]; 3] = [b"\"turn_started\"", b"\"turn_ended\"", b"\"phase_changed\""];

/// What the log says about its newest turn.
#[derive(Default)]
struct Turn {
    started: Option<i64>,
    ended: Option<Value>,
    waiting: bool,
}

impl Turn {
    /// Apply one event.
    ///
    /// Parameters: self - turn so far; event - log record; session - conversation ID.
    /// Returns: None.
    fn apply(&mut self, event: Value, session: &str) {
        let text = |name: &str| event.get(name).and_then(Value::as_str);
        match text("type") {
            Some("turn_started") => {
                let own = text("session_id") == Some(session);
                *self = Turn { started: own.then(|| nanoseconds(event.get("ts"))).flatten(), ..Turn::default() };
            }
            _ if self.started.is_none() || self.ended.is_some() => {}
            Some("phase_changed") => self.waiting = text("phase") == Some("permission_prompt"),
            Some("turn_ended") => self.ended = Some(event),
            _ => {}
        }
    }
}

/// Find the only event log of a conversation.
///
/// Parameters: home - Grok folder; session - conversation ID.
/// Returns: the log, or None when it is missing or not unique.
fn log(home: &Path, session: &str) -> Option<PathBuf> {
    let projects = fs::read_dir(home.join("sessions")).ok()?;
    let mut logs = projects
        .flatten()
        .map(|project| project.path().join(session).join("events.jsonl"))
        .filter(|path| path.exists());
    let only = logs.next()?;
    logs.next().is_none().then_some(only)
}

/// Tell how the last turn before this boot ended.
///
/// Parameters: session - conversation ID; home - Grok folder; requested_ns - when the turn was
/// sent; boot_ns - when the computer started.
/// Returns: "open", "shutdown" or "interrupted" with its end time; otherwise an empty state.
pub fn state(session: &str, home: &Path, requested_ns: i64, boot_ns: i64) -> State {
    if !is_uuid(session) {
        return UNKNOWN;
    }
    let mut turn = Turn::default();
    let read = log(home, session).is_some_and(|path| {
        each_line(&path, false, |line| {
            if MARKERS.iter().any(|marker| memmem::find(line, marker).is_some()) {
                if let Ok(event) = serde_json::from_slice(line) {
                    turn.apply(event, session);
                }
            }
        })
        .is_ok()
    });
    let Some(started) = turn.started.filter(|started| read && *started < boot_ns && !turn.waiting) else {
        return UNKNOWN;
    };
    let Some(end) = turn.ended else { return ("open", 0) };
    let Some(ended) = nanoseconds(end.get("ts")).filter(|ended| (started.max(requested_ns)..boot_ns).contains(ended)) else {
        return UNKNOWN;
    };
    match end.get("outcome").and_then(Value::as_str) {
        Some("cancelled") if end.pointer("/cancellation_context/trigger") == Some(&"shutdown".into()) => ("shutdown", 0),
        Some("interrupted") => ("interrupted", ended),
        _ => UNKNOWN,
    }
}
