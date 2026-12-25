//! Lifecycle hooks of Mistral Vibe sessions.
//!
//! Vibe runs the program for each event with a JSON payload on standard input.

pub mod events;
pub mod hooks_file;
pub mod reminders;
pub mod update_notice;

use crate::state;
use serde_json::{json, Map, Value};
use std::io::{self, Read};
use std::path::PathBuf;

const USAGE: &str = "expected --install VIBE_HOME, --prepare-launch VIBE_HOME, --workflow-context, --workflow-checkpoint, or a hook payload";

/// A decoded hook event.
pub type Payload = Map<String, Value>;

/// Run one hook command.
/// Parameters: arguments - command line without the program; input - hook payload source.
/// Returns: the JSON reply for Vibe, None when there is nothing to say, or the reason of failure.
pub fn run(arguments: &[String], input: &mut impl Read) -> io::Result<Option<Value>> {
    let words: Vec<&str> = arguments.iter().map(String::as_str).collect();
    eprintln!("vibe_hook::run command={:?}", words.first());
    let context = |text: String| json!({"hook_specific_output": {"additional_context": text}});
    let reply = match words[..] {
        ["--install", home] => hooks_file::install(&vibe_path(home)).map(|()| None)?,
        ["--prepare-launch", home] => {
            let home = vibe_path(home);
            hooks_file::install(&home)?;
            update_notice::dismiss(&home);
            None
        }
        ["--workflow-checkpoint"] => reminders::checkpoint(&payload(input)?).map(|text| {
            let mut reply = json!({"system_message": "Plan update overdue"});
            reply["hook_specific_output"] = context(text)["hook_specific_output"].take();
            reply
        }),
        ["--workflow-context"] => {
            let payload = payload(input)?;
            if events::is_unmatched_recovery(&payload) {
                Some(json!({
                    "decision": "deny",
                    "reason": "ACC stopped automatic continuation because Vibe did not reopen the saved conversation.",
                }))
            } else {
                reminders::startup(&payload).map(context)
            }
        }
        [] => {
            let payload = payload(input)?;
            if !events::is_unmatched_recovery(&payload) {
                events::capture(&payload)?;
            }
            None
        }
        _ => return Err(invalid(USAGE)),
    };
    eprintln!("vibe_hook::run replies={}", reply.is_some());
    Ok(reply)
}

/// Read the event from Vibe.
/// Parameters: input - payload source.
/// Returns: the payload, or an error when it is not a JSON object.
fn payload(input: &mut impl Read) -> io::Result<Payload> {
    let mut bytes = Vec::new();
    input.read_to_end(&mut bytes)?;
    match serde_json::from_slice(&bytes)? {
        Value::Object(payload) => Ok(payload),
        _ => Err(invalid("invalid hook payload")),
    }
}

/// Resolve a Vibe home from the command line or environment.
/// Parameters: path - directory, maybe with a leading `~`.
/// Returns: the expanded path.
fn vibe_path(path: &str) -> PathBuf {
    state::expand_home(path, &state::home_dir())
}

/// Read a text field.
/// Parameters: payload - hook event; key - field name.
/// Returns: the text, empty for a missing field or another type.
fn text<'a>(payload: &'a Payload, key: &str) -> &'a str {
    payload.get(key).and_then(Value::as_str).unwrap_or_default()
}

/// Tell whether a child agent sent the event.
/// Parameters: payload - hook event.
/// Returns: true when it names a parent session.
fn is_child(payload: &Payload) -> bool {
    payload.get("parent_session_id").is_some_and(crate::nvidia_proxy::translate::truthy)
}

/// Read a trimmed environment value.
/// Parameters: name - variable name.
/// Returns: the value, empty when unset.
fn variable(name: &str) -> String {
    std::env::var(name).unwrap_or_default().trim().to_string()
}

/// Describe refused input.
/// Parameters: message - reason.
/// Returns: the error.
fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}
