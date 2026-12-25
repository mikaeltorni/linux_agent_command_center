//! Reads prompts and replies from the session stores of agent CLIs.

pub mod attachments;
pub mod cleaning;
pub mod codex;
pub mod content;
pub mod opencode;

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
    #[serde(rename = "image_sources", skip_serializing_if = "Vec::is_empty")]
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
    fn is_user(&self) -> bool {
        self.role == "user"
    }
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
