//! Prompts from Antigravity's own history, as its hooks do not carry them.

use crate::{pytext, state};
use serde_json::Value;
use std::fs::File;
use std::io::{BufRead, BufReader, Seek, SeekFrom};

/// Read the prompts submitted in a time window.
/// Parameters: conversation - native ID; after, through - window in epoch seconds; offset - where to start.
/// Returns: the prompts, and the offset behind the last one.
pub fn submitted(conversation: &str, after: f64, through: f64, offset: u64) -> (Vec<String>, u64) {
    let mut found = (Vec::new(), offset);
    let Ok(file) = File::open(state::home_dir().join(".gemini/antigravity-cli/history.jsonl")) else { return found };
    let size = file.metadata().map_or(0, |metadata| metadata.len());
    let mut reader = BufReader::new(file);
    // A shorter file was rewritten, so its old offsets mean nothing.
    let mut position = if offset <= size { offset } else { 0 };
    if reader.seek(SeekFrom::Start(position)).is_err() {
        return found;
    }
    let mut line = Vec::new();
    while let Ok(1..) = reader.read_until(b'\n', &mut line) {
        position += line.len() as u64;
        if let Some(text) = prompt(&line, conversation, after, through) {
            found.0.push(text);
            found.1 = position;
        }
        line.clear();
    }
    eprintln!("history::submitted prompts={} offset={}", found.0.len(), found.1);
    found
}

/// Read one history line.
/// Parameters: line - JSON text; conversation, after, through - the wanted conversation and window.
/// Returns: its prompt, or None when it does not match.
fn prompt(line: &[u8], conversation: &str, after: f64, through: f64) -> Option<String> {
    let record: Value = serde_json::from_slice(line).ok()?;
    let at = record["timestamp"].as_i64()? as f64;
    let text = record["display"].as_str()?;
    let wanted = record["conversationId"] == conversation
        && after * 1000.0 < at
        && at <= through * 1000.0
        && !pytext::strip(text).is_empty()
        && !text.contains('\0');
    wanted.then(|| text.to_string())
}
