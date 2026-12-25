//! Reads the turns of a Cline session from its message file.

use super::Turn;
use super::content::{first, images, text, time};
use crate::worktree::extract;
use serde_json::{Value, json};
use std::fs;
use std::path::PathBuf;

/// Read the turns of a session.
///
/// Parameters: files - message files; events - receives log messages.
/// Returns: the turns in order.
pub fn turns(files: &[PathBuf], events: &mut Vec<Value>) -> Vec<Turn> {
    let mut turns = Vec::new();
    for path in files {
        let data = fs::read(path).map_err(|error| error.to_string());
        match data.and_then(|data| extract::parse(&data).ok_or_else(|| "not JSON".to_owned())) {
            Ok(data) => turns.extend(data["messages"].as_array().into_iter().flatten().filter_map(turn)),
            // A session has no file before its first message.
            Err(error) => events.push(json!(["debug", format!("cline history unavailable path={} error={error}", path.display())])),
        }
    }
    turns
}

/// Read one message.
///
/// Parameters: message - recorded message.
/// Returns: the turn, or None without text.
fn turn(message: &Value) -> Option<Turn> {
    let content = &message["content"];
    let shown = text(content);
    let turn = match message["role"].as_str()? {
        // A tool result is a user message without text.
        "user" if !shown.is_empty() => Turn::user(shown, images(content)),
        "assistant" => Turn::agent(shown),
        _ => None,
    };
    turn.map(|turn| Turn { at: time(first(message, &["timestamp", "createdAt", "ts"])), ..turn })
}
