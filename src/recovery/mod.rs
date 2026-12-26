//! Tell how the last turn of a saved conversation ended, so a restart resumes only cut-off work.

mod codex;
mod grok;
mod vibe;

use crate::clock;
use crate::state::{expand_home, home_dir};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

/// A state for the caller, with the end time in nanoseconds or zero.
type State = (&'static str, i64);

/// Nothing to resume, or nothing that can be trusted.
const UNKNOWN: State = ("", 0);

/// One question about a saved conversation.
#[derive(Deserialize)]
#[serde(tag = "agent", rename_all = "snake_case")]
pub enum Query {
    CodexEffort { path: PathBuf, session: String },
    Grok { session: String, home: String, requested_ns: i64, boot_ns: i64 },
    VibeCheckpoint(vibe::Location),
    Vibe(vibe::Turn),
}

/// Answer one question.
///
/// Parameters: query - decoded request.
/// Returns: the state or checkpoint; null when a checkpoint is missing.
pub fn answer(query: &Query) -> Value {
    match query {
        Query::CodexEffort { path, session } => json!(codex::effort(path, session)),
        Query::Grok { session, home, requested_ns, boot_ns } => {
            json!(grok::state(session, &grok_home(home), *requested_ns, *boot_ns))
        }
        Query::VibeCheckpoint(location) => json!(vibe::checkpoint(location)),
        Query::Vibe(turn) => json!(vibe::state(turn)),
    }
}

/// Find Grok's data folder.
///
/// Parameters: saved - path from the session, or empty.
/// Returns: the saved folder, the one in `GROK_HOME`, or the default.
fn grok_home(saved: &str) -> PathBuf {
    let named = [saved.to_owned(), std::env::var("GROK_HOME").unwrap_or_default()];
    let path = named.iter().find(|path| !path.is_empty()).map_or("~/.grok", |path| path.as_str());
    expand_home(path, &home_dir())
}

/// Tell whether text is a conversation ID such as `0190a6ff-7c1e-7000-8000-00000000000a`.
///
/// Parameters: text - possible ID.
/// Returns: True for hexadecimal groups of the standard lengths.
fn is_uuid(text: &str) -> bool {
    let groups: Vec<&str> = text.split('-').collect();
    groups.iter().map(|group| group.len()).eq([8, 4, 4, 4, 12])
        && groups.iter().all(|group| group.bytes().all(|byte| byte.is_ascii_hexdigit()))
}

/// Read a recorded time.
///
/// Parameters: value - ISO text, or a number of seconds or milliseconds.
/// Returns: nanoseconds since the epoch, or None outside the years 1970 to 3000.
fn nanoseconds(value: Option<&Value>) -> Option<i64> {
    let micros = match value? {
        Value::String(text) => clock::parse_iso(text)?,
        Value::Number(number) => {
            let number = number.as_f64()?;
            (if number > 1e12 { number * 1e3 } else { number * 1e6 }) as i64
        }
        _ => return None,
    };
    (1..32_503_680_000_000_000).contains(&micros).then(|| micros.saturating_mul(1000))
}

/// Read a JSON file.
///
/// Parameters: path - file to read.
/// Returns: its value, or None when it cannot be read.
fn read_json(path: &Path) -> Option<Value> {
    serde_json::from_slice(&std::fs::read(path).ok()?).ok()
}
