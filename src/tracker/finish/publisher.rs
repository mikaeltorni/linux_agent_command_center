//! Bridge the publisher and native tracker to the same completion ledger.
use super::{awaited_hooks, claim, hold_retarget, running_entries, running_tokens, speech, Claim, Object};
use serde::Deserialize;
use serde_json::{json, Value};
use std::io;
use std::path::PathBuf;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Tokens {
        entries: Vec<Object>,
        running: bool,
        previous: Vec<String>,
    },
    Hooks {
        state: Object,
        entries: Vec<Object>,
    },
    Snapshot {
        state: Object,
        snapshot: Object,
        now: i64,
    },
    Claim {
        root: PathBuf,
        entries: Vec<Object>,
        hooks: Vec<(String, String)>,
        completed: Option<(String, String)>,
        now: i64,
    },
    Message {
        message: String,
    },
    Hold {
        root: PathBuf,
        tmux_name: String,
        now: i64,
        duration_micros: i64,
    },
}

/// Dispatch lifecycle observations and preserve the publisher's claim variants.
/// Parameters: operation - typed publisher request with projected agent fields.
/// Returns: JSON response or ledger access error.
pub fn answer(operation: Operation) -> io::Result<Value> {
    eprintln!("operation=<completion>");
    let result = match operation {
        Operation::Tokens {
            entries,
            running,
            previous,
        } => {
            let previous: Vec<_> = previous.iter().map(String::as_str).collect();
            json!(running_tokens(&entries, running, &previous))
        }
        Operation::Hooks { state, entries } => json!(awaited_hooks(&state, &entries)),
        Operation::Snapshot {
            state,
            snapshot,
            now,
        } => json!(running_entries(&state, &snapshot, now)),
        Operation::Message { message } => json!(speech::completion_text(&message)),
        Operation::Hold {
            root,
            tmux_name,
            now,
            duration_micros,
        } => {
            hold_retarget(&root, &tmux_name, now, duration_micros)?;
            Value::Null
        }
        Operation::Claim {
            root,
            entries,
            hooks,
            completed,
            now,
        } => match claim(&root, &entries, &hooks, now, completed.as_ref())? {
            Claim::Covered => Value::Null,
            Claim::Nothing => Value::Bool(false),
            Claim::Finished => Value::Bool(true),
            Claim::Agent(token) => Value::String(token),
            Claim::Limited(row) => Value::Object(row),
        },
    };
    eprintln!("result=<completion>");
    Ok(result)
}
