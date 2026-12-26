//! Reports of Vibe: live session journals, and the daily totals of its web console.

use super::logs::record;
use super::tail::{Log, Tail};
use super::{timestamp, Days, Usage};
use serde::Deserialize;
use serde_json::Value;
use std::path::Path;

/// Start of the source name of the web console.
pub const CONSOLE: &str = "vibe-admin://";
/// Saved totals, in the tracker state directory.
pub const STATE: &str = "vibe_admin_usage.json";
const WORKSPACE: &str = "6b685734-9baf-462e-b0d0-4136b5dc5c63";

/// A line of a session journal.
#[derive(Deserialize)]
struct JournalLine {
    #[serde(default)]
    sequence: Value,
    payload: JournalPayload,
}

/// The changes of a journal line.
#[derive(Deserialize)]
struct JournalPayload {
    delta: Vec<Value>,
}

/// The running counters of a journal file: time, sequence, output and total.
#[derive(Default)]
pub struct Journal(Vec<(f64, i64, i64, i64)>);

impl Log for Journal {
    fn line(&mut self, line: &[u8]) {
        let Some(JournalLine { sequence, payload }) = record(line, &["\"tokenUsage\""]) else { return };
        for change in &payload.delta {
            let session = &change["state"]["session"];
            let count = |name: &str| session["tokenUsage"][name].as_i64().filter(|count| *count >= 0);
            if let (Some(at), Some(total)) = (timestamp(&session["updatedAt"]), count("totalTokens")) {
                self.0.push((at, sequence.as_i64().unwrap_or(0), count("outputTokens").unwrap_or(0), total));
            }
        }
    }
}

/// A journal file that is followed.
#[derive(Default)]
pub struct Segment {
    tail: Tail,
    journal: Box<Journal>,
    size: u64,
}

impl Segment {
    /// Read the new lines of the journal.
    ///
    /// Parameters: path - journal file.
    /// Returns: nothing; a file that cannot be read keeps its counters.
    pub fn refresh(&mut self, path: &Path) {
        let size = path.metadata().map_or(self.size, |metadata| metadata.len());
        if size == self.size {
            return;
        }
        match self.tail.read(path, Box::default, &mut self.journal) {
            Ok(()) => self.size = size,
            Err(error) => eprintln!("cannot read {}: {error}", path.display()),
        }
    }
}

/// Turn the running counters of a session into reports.
///
/// Parameters: segments - journal files of the session; since - start of the longest rate window.
/// Returns: the usage, which only the rates use.
pub fn session<'a>(segments: impl Iterator<Item = &'a Segment>, since: f64) -> Usage {
    let mut samples: Vec<_> = segments.flat_map(|segment| segment.journal.0.iter().copied()).collect();
    samples.sort_by(|left, right| left.0.total_cmp(&right.0).then(left.1.cmp(&right.1)));
    let (mut total_before, mut output_before, mut usage) = (0, 0, Usage::default());
    for (at, _, output, total) in samples {
        if total > total_before {
            let tokens = if output >= output_before { output - output_before } else { output };
            usage.add(at, tokens, 0, "", since);
        }
        total_before = total_before.max(total);
        output_before = output_before.max(output);
    }
    usage
}

/// The saved daily totals of the web console.
pub struct Console {
    /// Whether the console may be read.
    pub enabled: bool,
    /// Name of the source.
    pub source: String,
    /// Tokens by day.
    pub days: Days,
    /// Whether the last read asked for a login.
    pub login_required: bool,
    /// Day of the last read, or null.
    pub fetched_day: Value,
    /// Error of the last read, or null.
    pub error: Value,
}

/// Read the settings of the web console.
/// Parameters: none; reads the environment.
/// Returns: the workspace, and whether the console may be read.
pub fn settings() -> (String, bool) {
    let variable = |name: &str| std::env::var(name).ok().map(|value| crate::pytext::strip(&value).to_string());
    let workspace = variable("ACC_VIBE_ADMIN_WORKSPACE_ID").unwrap_or_else(|| WORKSPACE.to_string());
    let switch = variable("ACC_VIBE_ADMIN_USAGE").unwrap_or_default().to_lowercase();
    let enabled = !workspace.is_empty() && !["0", "false", "no"].contains(&switch.as_str());
    (workspace, enabled)
}

/// Read the saved totals of the web console.
/// Parameters: saved - contents of its state file.
/// Returns: positive tokens by valid day.
pub fn saved_days(saved: &crate::tracker::Object) -> Days {
    let days = saved.get("daily").and_then(Value::as_object).into_iter().flatten();
    days.filter_map(|(day, tokens)| Some((day.clone(), tokens.as_i64().filter(|tokens| *tokens > 0 && is_date(day))?))).collect()
}

impl Console {
    /// Read the settings and the saved totals.
    ///
    /// Parameters: state - tracker state directory.
    /// Returns: the totals; empty when the console is switched off.
    pub fn read(state: &Path) -> Self {
        let (workspace, enabled) = settings();
        let saved = if enabled { crate::tracker::read_or_empty(&state.join(STATE)) } else { Default::default() };
        let text = |name: &str| saved.get(name).filter(|value| value.is_string()).cloned().unwrap_or_default();
        Self {
            enabled,
            source: format!("{CONSOLE}{workspace}"),
            days: saved_days(&saved),
            login_required: saved.get("login_required").is_some_and(super::filled),
            fetched_day: text("fetched_day"),
            error: text("error"),
        }
    }
}

/// Tell whether a text has the form YYYY-MM-DD.
///
/// Parameters: text - any text.
/// Returns: true for a date.
fn is_date(text: &str) -> bool {
    text.len() == 10 && text.bytes().enumerate().all(|(index, byte)| if index == 4 || index == 7 { byte == b'-' } else { byte.is_ascii_digit() })
}
