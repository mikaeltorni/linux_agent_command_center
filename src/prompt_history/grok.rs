//! Reads the turns of a Grok session from its update log.

use super::content::{first, images, plain, text, time};
use super::{Turn, each_record};
use serde_json::Value;
use std::path::PathBuf;

/// A message that Grok records in pieces.
struct Stream {
    /// `user` or `agent`.
    role: &'static str,
    /// Position of its prompt in the session.
    prompt: Value,
    /// Text so far.
    text: String,
    /// Sources of the pictures so far.
    images: Vec<String>,
    /// Time of the last piece with text.
    at: String,
}

/// Turns found so far.
#[derive(Default)]
struct History {
    turns: Vec<Turn>,
    /// Message that is still being read.
    open: Option<Stream>,
}

/// Read the turns of a session.
///
/// Parameters: files - update logs in order; events - receives log messages.
/// Returns: the turns in order.
pub fn turns(files: &[PathBuf], events: &mut Vec<Value>) -> Vec<Turn> {
    let mut history = History::default();
    each_record(files, events, |_| true, |record| history.add(&record));
    history.close();
    history.turns
}

impl History {
    /// Add one record.
    ///
    /// Parameters: record - record of the update log.
    /// Returns: None.
    fn add(&mut self, record: &Value) {
        let update = &record["params"]["update"];
        let at = time(first(record, &["timestamp", "time"]));
        let content = first(update, &["content", "text"]);
        match update["sessionUpdate"].as_str() {
            Some("user_message_chunk") => return self.stream("user", update, content, at),
            Some("agent_message_chunk") => return self.stream("agent", update, content, at),
            _ => self.close(),
        }
        let turn = match update["sessionUpdate"].as_str() {
            Some("user_message") => Turn::user(text(content), images(content)),
            Some("agent_message") => Turn::agent(text(content)),
            Some("turn_completed") => {
                if let Some(last) = self.turns.last_mut().filter(|turn| !turn.is_user()) {
                    last.phase = "end_turn".to_owned();
                }
                None
            }
            // Earlier versions wrote prompts as plain messages.
            _ if record["role"] == "user" => Turn::user(text(&record["content"]), images(&record["content"])),
            _ => None,
        };
        self.turns.extend(turn.map(|turn| Turn { at, ..turn }));
    }

    /// Add one piece of a message.
    ///
    /// Parameters: role - writer; update - record of the piece; content - its content; at - its time.
    /// Returns: None.
    fn stream(&mut self, role: &'static str, update: &Value, content: &Value, at: String) {
        let prompt = &update["_meta"]["promptIndex"];
        if self.open.as_ref().is_some_and(|open| open.role != role || open.prompt != *prompt) {
            self.close();
        }
        let open = self.open.get_or_insert_with(|| Stream {
            role,
            prompt: prompt.clone(),
            text: String::new(),
            images: Vec::new(),
            at: at.clone(),
        });
        // Pieces end inside sentences, so their outer spaces belong to the text.
        let piece = match content["type"].as_str() {
            Some("text" | "input_text" | "output_text") => plain(&content["text"]),
            _ => content.as_str().map_or_else(|| text(content), str::to_owned),
        };
        if !piece.is_empty() && !at.is_empty() {
            open.at = at;
        }
        open.text += &piece;
        open.images.append(&mut images(content));
    }

    /// End the message that is still being read.
    ///
    /// Parameters: none.
    /// Returns: None.
    fn close(&mut self) {
        let Some(Stream { role, text, images, at, .. }) = self.open.take() else { return };
        let text = crate::pytext::strip(&text).to_owned();
        let turn = if role == "user" { Turn::user(text, images) } else { Turn::agent(text) };
        self.turns.extend(turn.map(|turn| Turn { at, ..turn }));
    }
}
