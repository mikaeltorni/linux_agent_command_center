//! Turns in Claude Code transcripts.

use super::{active_segments, duration, is_quota_error, stem, text, timestamp, truthy, Span, Waits};
use crate::worktree::records;
use memchr::memmem::Finder;
use serde_json::Value;
use std::io;
use std::path::Path;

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
