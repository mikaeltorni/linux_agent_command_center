//! Reads prompts and replies from the session stores of agent CLIs.

pub mod antigravity;
pub mod attachments;
pub mod claude;
pub mod cleaning;
pub mod cline;
pub mod codex;
pub mod content;
pub mod grok;
pub mod opencode;
pub mod records;
pub mod vibe;

use crate::worktree::extract;
use crate::worktree::records::each_line;
use serde::Serialize;
use serde_json::{Value, json};
use std::fmt::Display;
use std::path::{Path, PathBuf};

/// One prompt or reply.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct Turn {
    /// `user` or `agent`.
    role: &'static str,
    /// Visible text.
    text: String,
    /// Sources of the attached pictures, empty where only their presence is known.
    #[serde(rename = "_images", skip_serializing_if = "Vec::is_empty")]
    images: Vec<String>,
    /// Kind of reply, such as `final_answer`.
    #[serde(skip_serializing_if = "String::is_empty")]
    phase: String,
    /// Time in UTC.
    #[serde(skip_serializing_if = "String::is_empty")]
    at: String,
    /// Model of the turn.
    #[serde(skip_serializing_if = "String::is_empty")]
    model: String,
    /// Reasoning effort of the turn.
    #[serde(skip_serializing_if = "String::is_empty")]
    effort: String,
}

impl Turn {
    /// Start a prompt.
    ///
    /// Parameters: text - what the user wrote; images - sources of the pictures.
    /// Returns: the turn, or None when it holds neither.
    fn user(text: String, images: Vec<String>) -> Option<Self> {
        (!text.is_empty() || !images.is_empty()).then(|| Self { role: "user", text, images, ..Self::default() })
    }

    /// Start a reply.
    ///
    /// Parameters: text - what the agent wrote.
    /// Returns: the turn, or None without text.
    fn agent(text: String) -> Option<Self> {
        (!text.is_empty()).then(|| Self { role: "agent", text, ..Self::default() })
    }

    /// Tell whether the user wrote this turn.
    ///
    /// Parameters: none.
    /// Returns: true for a prompt.
    pub fn is_user(&self) -> bool {
        self.role == "user"
    }
}

/// Read the turns of a session that has one kind of transcript.
///
/// Parameters: kind - session kind; files - transcripts in order; launch - prompt that ACC launched with.
/// Returns: the turns in order, and log messages as `[level, text]`.
pub fn turns(kind: &str, files: &[PathBuf], launch: &str) -> (Vec<Turn>, Vec<Value>) {
    let mut events = Vec::new();
    let turns = match kind {
        "antigravity" => antigravity::turns(files, launch, &mut events),
        "claude" => claude::turns(files, &mut events),
        "cline" => cline::turns(files, &mut events),
        "grok" => grok::turns(files, &mut events),
        "vibe" => vibe::turns(files, launch, &mut events),
        _ => Vec::new(),
    };
    (turns, events)
}

/// Describe a transcript that cannot be read.
///
/// Parameters: path - transcript; error - cause.
/// Returns: the log message as `[level, text]`.
fn unreadable(path: &Path, error: &dyn Display) -> Value {
    json!(["warning", format!("prompt history transcript read failed path={} error={error}", path.display())])
}

/// Pass the records of transcripts to a function. Damaged lines are skipped.
///
/// Parameters: files - transcripts in order; events - receives log messages; wanted - tells whether a line is worth parsing; visit - receives each record.
/// Returns: None.
fn each_record(
    files: &[PathBuf],
    events: &mut Vec<Value>,
    wanted: impl Fn(&[u8]) -> bool,
    mut visit: impl FnMut(Value),
) {
    for path in files {
        let outcome = each_line(path, false, |line| {
            if wanted(line) {
                extract::parse(line).filter(Value::is_object).into_iter().for_each(&mut visit);
            }
        });
        if let Err(error) = outcome {
            events.push(unreadable(path, &error));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    /// Read turns from a transcript with the given records.
    ///
    /// Parameters: kind - session kind; content - transcript text.
    /// Returns: the turns as JSON.
    fn read(kind: &str, content: &str) -> Value {
        let path = std::env::temp_dir().join(format!("acc-turns-{kind}-{}", std::process::id()));
        fs::write(&path, content).expect("write transcript");
        let (turns, events) = turns(kind, std::slice::from_ref(&path), "");
        fs::remove_file(&path).expect("remove transcript");
        assert!(events.is_empty());
        json!(turns)
    }

    /// Pieces of one Grok message form one turn.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn joins_grok_pieces() {
        let piece = |kind: &str, text: &str, prompt: u8| {
            json!({"timestamp": 1_790_000_000, "params": {"update": {
                "sessionUpdate": kind, "content": {"type": "text", "text": text}, "_meta": {"promptIndex": prompt}
            }}})
        };
        let done = json!({"params": {"update": {"sessionUpdate": "turn_completed"}}});
        let records = [
            piece("user_message_chunk", "Fix ", 0),
            piece("user_message_chunk", "it", 0),
            piece("agent_message_chunk", "Done", 0),
            done,
            piece("user_message_chunk", "More", 1),
        ];
        let at = "2026-09-21T14:13:20+00:00";
        assert_eq!(
            read("grok", &records.map(|record| record.to_string()).join("\n")),
            json!([
                {"role": "user", "text": "Fix it", "at": at},
                {"role": "agent", "text": "Done", "phase": "end_turn", "at": at},
                {"role": "user", "text": "More", "at": at},
            ])
        );
    }

    /// Cline tool results are no prompts.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn skips_cline_tool_results() {
        let messages = json!({"messages": [
            {"role": "user", "content": [{"type": "text", "text": "Go"}, {"type": "image", "data": "eA=="}]},
            {"role": "assistant", "content": "Done"},
            {"role": "user", "content": [{"type": "tool_result", "content": "x"}]},
        ]});
        assert_eq!(
            read("cline", &messages.to_string()),
            json!([
                {"role": "user", "text": "Go", "_images": ["data:image/png;base64,eA=="]},
                {"role": "agent", "text": "Done"},
            ])
        );
    }

    /// Antigravity counts pictures whose files it does not name.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn counts_antigravity_uploads() {
        let record = json!({
            "type": "USER_INPUT", "source": "USER_EXPLICIT",
            "content": "<USER_REQUEST>\nLook\n</USER_REQUEST>\nThe user has uploaded 2 image(s):",
            "media": [{"mime_type": "image/png", "uri": "/a.png"}],
        });
        assert_eq!(
            read("antigravity", &record.to_string()),
            json!([{"role": "user", "text": "Look", "_images": ["/a.png", ""]}])
        );
    }
}
