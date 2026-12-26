//! The last turn in Vibe's saved conversation.

use super::{read_json, State, UNKNOWN};
use crate::sessions::rows::is_empty;
use crate::state::{expand_home, home_dir};
use crate::worktree::records;
use serde::Deserialize;
use serde_json::Value;
use std::path::{absolute, Path, PathBuf};

const NOTHING_LEFT: &str = "Interrupted: nothing was left to resume after the restart";
const RESTARTED: &str = "Interrupted after the app server restarted";
const STOPPED_ON_PURPOSE: [&str; 4] = ["client interrupt", "approval cancel_turn", "token_limit", "price_limit"];

/// Where a conversation is saved. Empty paths use the next more general one.
#[derive(Deserialize)]
pub struct Location {
    session: String,
    home: String,
    transcript: String,
    storage: String,
}

/// The turn that the tracker recorded.
#[derive(Deserialize)]
pub struct Turn {
    location: Location,
    turn: String,
    boot_ns: i64,
    /// The system journal already shows that a shutdown cut the turn off.
    shutdown: bool,
    /// When the conversation was opened again, or zero.
    reopened_ns: i64,
}

/// Find the saved state of a conversation.
///
/// Parameters: location - where to look.
/// Returns: the conversation folder and its state file, or None unless both name this conversation.
pub fn checkpoint(location: &Location) -> Option<(PathBuf, PathBuf)> {
    let session = &location.session;
    if session.len() != 36 || !session.bytes().all(|byte| byte.is_ascii_hexdigit() || byte == b'-') {
        return None;
    }
    let root = if !location.transcript.is_empty() {
        PathBuf::from(&location.transcript)
    } else {
        let base = if location.storage.is_empty() {
            // VIBE_HOME is not used: it could name another account.
            let home = if location.home.is_empty() { "~/.vibe" } else { &location.home };
            expand_home(home, &home_dir()).join("logs/session")
        } else {
            expand_home(&location.storage, &home_dir())
        };
        absolute(base).ok()?.join("unified").join(session)
    };
    if !root.is_absolute() || root.file_name()? != session.as_str() {
        return None;
    }
    let pointer = read_json(&root.join("CURRENT"))?;
    let generation = pointer.get("generation")?.as_str()?;
    if pointer.get("session_id")? != session || generation.is_empty() || !generation.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    let state = root.join("generations").join(generation).join("projection-state.json");
    state.is_file().then_some((root, state))
}

/// Read the newest state: the saved snapshot with the later journal entries applied.
///
/// Parameters: root - conversation folder; state - state file.
/// Returns: the state, or None when any part is damaged.
fn projection(root: &Path, state: &Path) -> Option<Value> {
    let mut saved = read_json(state)?;
    let sequence = saved.get("snapshot_sequence").cloned();
    let mut newest = saved.get_mut("snapshot")?.take();
    let mut journals: Vec<PathBuf> = std::fs::read_dir(root.join("journal"))
        .into_iter()
        .flatten()
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| path.extension().is_some_and(|extension| extension == "jsonl"))
        .collect();
    journals.sort();
    for journal in journals {
        for mut record in records::vibe(&journal, false).ok()? {
            if record.get("sequence")?.as_f64()? <= sequence.as_ref()?.as_f64()? || record.get("type")? != "projection_delta" {
                continue;
            }
            for delta in record.pointer_mut("/payload/delta")?.as_array_mut()? {
                if let Some(state) = delta.as_object_mut()?.remove("state").filter(Value::is_object) {
                    newest = state;
                }
            }
        }
    }
    newest.is_object().then_some(newest)
}

/// Tell how the recorded turn ended.
///
/// Parameters: query - the turn and where it is saved.
/// Returns: "open", "complete" with its end time, "prompt" when it must be continued, or
/// "check_shutdown" with its end time when only the system journal can tell; otherwise empty.
pub fn state(query: &Turn) -> State {
    if query.turn.is_empty() {
        return UNKNOWN;
    }
    checkpoint(&query.location)
        .and_then(|(root, state)| projection(&root, &state))
        .map_or(UNKNOWN, |projection| judge(&projection, query))
}

/// Judge the last turn of a conversation.
///
/// Parameters: projection - newest state; query - the recorded turn.
/// Returns: the state described at `state`.
fn judge(projection: &Value, query: &Turn) -> State {
    let turn = &projection["latestTurn"];
    if turn["id"] != query.turn.as_str()
        || turn["sessionId"] != query.location.session.as_str()
        || !is_empty(projection.get("activeCallbacks"))
        || !is_empty(projection["turnQueue"].get("items"))
    {
        return UNKNOWN;
    }
    let time = |name: &str| turn[name].as_i64().map_or(0, |milliseconds| milliseconds.saturating_mul(1_000_000));
    let (started, ended) = (time("startedAt"), time("completedAt"));
    let before_boot = 0 < started && started < query.boot_ns;
    let status = turn["status"].as_str().unwrap_or("");
    let reason = turn["reason"].as_str().unwrap_or("");
    let interrupted = status == "interrupted";
    if query.reopened_ns != 0 {
        let by_restart = interrupted && [NOTHING_LEFT, RESTARTED].contains(&reason);
        return if before_boot && ended >= query.reopened_ns && by_restart { ("prompt", 0) } else { UNKNOWN };
    }
    if status == "completed" && ended > 0 {
        return ("complete", ended);
    }
    if status == "in_progress" && before_boot && ended == 0 {
        return ("open", 0);
    }
    if ended >= query.boot_ns {
        return UNKNOWN;
    }
    if interrupted && reason == NOTHING_LEFT {
        return ("prompt", 0);
    }
    // The saved error code is Vibe's own. A failed connection may have no HTTP status.
    let failed = |code: &str| status == "failed" && turn["error"]["code"] == code;
    let http = &turn["error"]["details"]["httpStatus"];
    let connection_lost = failed("model_stream_incomplete")
        || failed("incomplete_stream")
        || (failed("model_stream_failed") && http.is_null());
    if connection_lost || (interrupted && !STOPPED_ON_PURPOSE.contains(&reason)) {
        return match query.shutdown {
            true => ("prompt", 0),
            false if ended > 0 => ("check_shutdown", ended),
            false => UNKNOWN,
        };
    }
    let retry = failed("model_stream_failed") && http.as_i64().is_some_and(|code| code == 408 || (500..600).contains(&code));
    if retry { ("prompt", 0) } else { UNKNOWN }
}
