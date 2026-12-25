//! Reads the turns of a Vibe session from its journals and chunk files.

use super::content::{images, text};
use super::{Turn, attachments, cleaning, unreadable};
use crate::worktree::records;
use serde_json::Value;
use std::collections::HashSet;
use std::path::PathBuf;

/// Read the turns of a session.
///
/// Parameters: files - transcripts in order; launch - prompt that ACC launched with; events - receives log messages.
/// Returns: the turns in Vibe's own order.
pub fn turns(files: &[PathBuf], launch: &str, events: &mut Vec<Value>) -> Vec<Turn> {
    let mut found = Vec::new();
    for path in files {
        match records::vibe(path, false) {
            Ok(records) => found.extend(records),
            Err(error) => events.push(unreadable(path, &error)),
        }
    }
    order(found, launch).iter().filter_map(turn).collect()
}

/// Reduce a prompt to the text that identifies it.
///
/// Parameters: text - recorded prompt.
/// Returns: the text without launcher text and pictures.
fn identity(text: &str) -> String {
    attachments::identity(&cleaning::clean(text, "vibe", 0))
}

/// Tell whether a record is a message that the user sent.
///
/// Parameters: record - chat record.
/// Returns: false for replies and injected input.
fn is_prompt(record: &Value) -> bool {
    record["message"]["role"] == "user" && record["source"] != "injection"
}

/// Sort chat records by turn and drop repeated submissions.
///
/// Parameters: records - records of all files; launch - prompt that ACC launched with.
/// Returns: the chat records in order.
fn order(records: Vec<Value>, launch: &str) -> Vec<Value> {
    let (mut ordered, mut seen) = (Vec::new(), HashSet::new());
    let mut launch = identity(launch);
    for record in records {
        let message = &record["message"];
        if message["role"] != "user" && message["role"] != "assistant" {
            continue;
        }
        if is_prompt(&record) {
            if client_id(message).is_some_and(|id| !seen.insert(id.to_owned())) {
                continue;
            }
            // Chunk order can put a steering message before the launch in turn zero.
            if !launch.is_empty() && record["turn_index"] == 0 && identity(&text(&message["content"])) == launch {
                ordered.insert(0, record);
                launch.clear();
                continue;
            }
        }
        ordered.push(record);
    }
    if ordered.iter().all(|record| record["turn_index"].is_i64()) {
        ordered.sort_by_key(|record| record["turn_index"].as_i64());
    }
    ordered
}

/// Identify a submitted message, which chunks can repeat.
///
/// Parameters: message - user message.
/// Returns: the first client message ID.
fn client_id(message: &Value) -> Option<&str> {
    let parts = message["content"].as_array()?;
    parts.iter().filter_map(|part| part["_meta"]["vibe_client_message_id"].as_str()).find(|id| !id.is_empty())
}

/// Read one chat record.
///
/// Parameters: record - chat record.
/// Returns: its turn, or None for injected input, reasoning and tool calls.
fn turn(record: &Value) -> Option<Turn> {
    let content = &record["message"]["content"];
    if record["message"]["role"] == "assistant" {
        return Turn::agent(text(content));
    }
    is_prompt(record).then(|| Turn::user(text(content), images(content)))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// The launch comes first, repeats are dropped and turns are sorted.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn orders_messages() {
        let user = |turn: i64, id: &str, text: &str| {
            json!({"turn_index": turn, "message": {"role": "user", "content": [
                {"type": "text", "text": text, "_meta": {"vibe_client_message_id": id}}]}})
        };
        let mut injected = user(0, "x", "Hidden");
        injected["source"] = json!("injection");
        let records = vec![
            json!({"turn_index": 1, "message": {"role": "assistant", "content": "Done"}}),
            user(0, "b", "Steer"),
            injected,
            user(0, "a", "Launch"),
            user(0, "a", "Launch"),
            json!({"turn_index": 0, "message": {"role": "tool", "content": "Out"}}),
        ];
        let turns: Vec<_> = order(records, "Launch").iter().filter_map(turn).map(|turn| turn.text).collect();
        assert_eq!(turns, ["Launch", "Steer", "Done"]);
    }
}
