//! Turns in the rollouts of Codex and the CLIs built on it.

use super::{active_segments, duration, is_quota_error, stem, text, timestamp, truthy, Span, Waits};
use crate::worktree::records;
use memchr::memmem::Finder;
use serde::Deserialize;
use serde_json::Value;
use std::collections::HashSet;
use std::io;
use std::path::Path;

/// The fields of a rollout line that tell time. Tool texts are skipped, not decoded.
#[derive(Deserialize)]
struct Line {
    #[serde(default, rename = "type")]
    kind: Value,
    #[serde(default)]
    timestamp: Value,
    payload: Payload,
}

#[derive(Deserialize)]
struct Payload {
    #[serde(rename = "type")]
    event: String,
    #[serde(default)]
    turn_id: Value,
    #[serde(default)]
    name: Value,
    #[serde(default)]
    call_id: Value,
    #[serde(default)]
    duration_ms: Value,
    #[serde(default)]
    info: Value,
}

/// Read complete and interrupted turns without the waits for answers and rate limits.
///
/// Parameters: path - rollout.
/// Returns: the active periods, or why the file is unreadable.
pub fn spans(path: &Path) -> io::Result<Vec<Span>> {
    let markers = [
        "\"task_started\"", "\"turn_started\"", "\"task_complete\"", "\"turn_complete\"", "\"turn_aborted\"",
        "\"error\"", "\"stream_error\"", "\"request_user_input\"",
    ]
    .map(Finder::new);
    let answers = ["\"function_call_output\"", "\"custom_tool_call_output\""].map(Finder::new);
    let tokens = Finder::new("\"token_count\"");
    let mut seen = HashSet::new();
    let mut started = None;
    let mut turn = None;
    let mut waits = Waits::default();
    let mut spans = Vec::new();
    records::each_line(path, false, |line| {
        let has = |finder: &Finder| finder.find(line).is_some();
        if !(markers.iter().any(has)
            || !waits.questions.is_empty() && answers.iter().any(has)
            || waits.quota_since.is_some() && has(&tokens))
        {
            return;
        }
        let Ok(Line { kind, timestamp: at, payload }) = serde_json::from_slice(line) else { return };
        let Some(at) = timestamp(&at) else { return };
        let is_event = kind == "event_msg";
        let event = payload.event.as_str();
        let turn_id = text(&payload.turn_id);
        match event {
            "task_started" | "turn_started" if is_event => {
                (started, turn) = (Some(at), turn_id);
                waits = Waits::default();
                return;
            }
            "task_complete" | "turn_complete" | "turn_aborted" if is_event => {
                if turn_id.is_some() && turn.is_some() && turn_id != turn {
                    return;
                }
                let waiting = waits.finish(at);
                turn = None;
                let begun = started.take().or_else(|| duration(&payload.duration_ms).map(|length| at - length));
                let Some(begun) = begun else { return };
                let name = turn_id.unwrap_or_else(|| format!("{}:{begun:?}", stem(path)));
                if seen.insert(name.clone()) {
                    spans.extend(active_segments(&format!("codex:{name}"), begun, at, waiting));
                }
                return;
            }
            _ if started.is_none() => return,
            "error" | "stream_error" if is_event => {
                let record: Value = serde_json::from_slice(line).unwrap_or_default();
                if is_quota_error(&record["payload"]) {
                    waits.limited(&record["payload"], at);
                }
            }
            "token_count" if truthy(&payload.info) => waits.resumed(at),
            _ => {}
        }
        let Some(call) = payload.call_id.as_str() else { return };
        match event {
            "function_call" | "custom_tool_call" if payload.name == "request_user_input" => {
                waits.questions.insert(call.to_owned(), at);
            }
            "function_call_output" | "custom_tool_call_output" => waits.answered(call, at),
            _ => {}
        }
    })?;
    Ok(spans)
}
