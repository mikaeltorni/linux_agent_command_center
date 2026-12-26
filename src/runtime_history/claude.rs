//! Turns in Claude Code transcripts.

use super::{active_segments, duration, is_quota_error, stem, text, timestamp, truthy, Span, Waits};
use crate::worktree::records;
use memchr::memmem::Finder;
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

/// Read the recorded turn durations without the waits for answers and rate limits.
///
/// Parameters: path - transcript.
/// Returns: the active periods, or why the file is unreadable.
pub fn spans(path: &Path) -> io::Result<Vec<Span>> {
    let markers = ["\"turn_duration\"", "\"AskUserQuestion\"", "\"api_error\""].map(Finder::new);
    let answer = Finder::new("\"tool_result\"");
    let reply = Finder::new("\"assistant\"");
    let mut waits = Waits::default();
    let mut spans = Vec::new();
    records::each_line(path, false, |line| {
        let has = |finder: &Finder| finder.find(line).is_some();
        if !(markers.iter().any(has)
            || !waits.questions.is_empty() && has(&answer)
            || waits.quota_since.is_some() && has(&reply))
        {
            return;
        }
        let Ok(row) = serde_json::from_slice::<Value>(line) else { return };
        let at = timestamp(&row["timestamp"]);
        if row["subtype"] == "api_error" && is_quota_error(&row) {
            if let Some(at) = at {
                waits.limited(&row, at);
            }
            return;
        }
        if row["subtype"] == "turn_duration" {
            let waiting = waits.finish(at.unwrap_or_default());
            if let (Some(end), Some(length)) = (at, duration(&row["durationMs"])) {
                let name = text(&row["uuid"]).unwrap_or_else(|| format!("{}:{end:?}", stem(path)));
                spans.extend(active_segments(&format!("claude:{name}"), end - length, end, waiting));
            }
            return;
        }
        let Some(at) = at else { return };
        if row["type"] == "assistant" && !truthy(&row["error"]) && !truthy(&row["isApiErrorMessage"]) {
            waits.resumed(at);
        }
        for block in row["message"]["content"].as_array().into_iter().flatten() {
            if block["type"] == "tool_use" && block["name"] == "AskUserQuestion" {
                if let Some(call) = block["id"].as_str() {
                    waits.questions.insert(call.to_owned(), at);
                }
            } else if block["type"] == "tool_result" {
                waits.answered(block["tool_use_id"].as_str().unwrap_or_default(), at);
            }
        }
    })?;
    Ok(spans)
}

/// Print one continuation decision without transcript contents.
///
/// Parameters: value - continuation decision.
/// Returns: the same decision.
fn answer(value: bool) -> bool {
    eprintln!("result={value}");
    value
}

/// Tell whether the discovered Claude transcript permits continuation.
///
/// Parameters: session_id - exact top-level session; requested_ns - receipt cutoff;
///     boot_ns - current boot cutoff; files - discovered transcripts.
/// Returns: true only for one matching transcript with no finish or pending question.
pub fn turn_can_continue(session_id: &str, requested_ns: i64, boot_ns: i64, files: &[PathBuf]) -> bool {
    eprintln!("claude::turn_can_continue session={session_id} files={} requested_ns={requested_ns} boot_ns={boot_ns}", files.len());
    if files.len() != 1 || files[0].file_stem().and_then(|stem| stem.to_str()) != Some(session_id) {
        return answer(false);
    }
    let Ok(bytes) = fs::read(&files[0]) else { return answer(false) };
    let markers = ["\"assistant\"", "\"user\"", "\"turn_duration\""].map(Finder::new);
    let mut pending = HashSet::new();
    let mut finished = false;
    let mut final_reply = false;
    let empty = Map::new();
    for line in bytes.split(|byte| *byte == b'\n') {
        if !markers.iter().any(|marker| marker.find(line).is_some()) {
            continue;
        }
        let Ok(row) = serde_json::from_slice::<Value>(line) else { continue };
        if !row.is_object() || row["sessionId"].as_str() != Some(session_id) || truthy(&row["isSidechain"]) {
            continue;
        }
        let Some(at) = timestamp(&row["timestamp"]) else { continue };
        let at_ns = at * 1_000_000_000.0;
        if at_ns < requested_ns as f64 {
            continue;
        }
        if at_ns >= boot_ns as f64 || row["subtype"] == "turn_duration" && final_reply {
            finished = true;
            break;
        }
        let message = if truthy(&row["message"]) {
            let Some(message) = row["message"].as_object() else { return answer(false) };
            message
        } else {
            &empty
        };
        if row["type"] == "assistant" {
            let stop = message.get("stop_reason").unwrap_or(&Value::Null);
            if stop.is_array() || stop.is_object() {
                return answer(false);
            }
            final_reply = matches!(stop.as_str(), Some("end_turn" | "stop_sequence"))
                && !truthy(&row["error"]) && !truthy(&row["isApiErrorMessage"]);
        }
        let Some(content) = message.get("content").and_then(Value::as_array) else { continue };
        for block in content {
            let Some(block) = block.as_object() else { continue };
            let kind = block.get("type").and_then(Value::as_str);
            if kind == Some("tool_use") {
                let name = block.get("name").unwrap_or(&Value::Null);
                if name.is_array() || name.is_object() {
                    return answer(false);
                }
                if matches!(name.as_str(), Some("AskUserQuestion" | "ExitPlanMode")) {
                    if let Some(id) = block.get("id").and_then(Value::as_str) {
                        pending.insert(id.to_owned());
                    }
                }
            } else if kind == Some("tool_result")
                && !block.get("is_error").is_some_and(truthy)
            {
                let id = block.get("tool_use_id").unwrap_or(&Value::Null);
                if id.is_array() || id.is_object() {
                    return answer(false);
                }
                if let Some(id) = id.as_str() {
                    pending.remove(id);
                }
            }
        }
    }
    answer(!finished && !final_reply && pending.is_empty())
}
