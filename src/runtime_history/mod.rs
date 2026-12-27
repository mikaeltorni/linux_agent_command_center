//! Reads when agents really worked from the CLIs' own histories.
//!
//! Waits for an answer or for a rate limit are cut out of every turn.

mod cache;
mod capture;
mod claude;
mod codex;
mod databases;
mod discovery;
pub(crate) use discovery::collect as collect_observations;
mod lookup;
mod sources;
mod states;
mod vibe;

pub use cache::collect;
pub use vibe::turn_spans;

use regex_lite::Regex;
use serde::Deserialize;
use serde_json::{json, Value};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

/// Stable turn name with the start and end of one active period, in epoch seconds.
pub type Span = (String, f64, f64);
/// Start and end of a time without work.
type Wait = (f64, f64);

/// One recovery-helper request from the Python compatibility facade.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum RecoveryOperation {
    Lookup(lookup::Lookup),
    Validate(lookup::Validation),
    ClaudeMatch { project: PathBuf, rows: Vec<(PathBuf,String)> },
    ClinePaths { cwd: PathBuf, home: PathBuf, settings: std::collections::HashMap<String,String> },
    Rollouts { roots: Vec<PathBuf> },
    SelectLaunch { launch: discovery::Launch },
    RolloutExists { root: PathBuf, id: String, command: Vec<String>, prompt: Option<String>, since: Option<serde_json::Number> },
    Recent { paths: Vec<PathBuf>, since: Option<serde_json::Number> },
    ClaudeSessions { home: PathBuf, limit: i64 },
    GrokCapture { root: PathBuf, since: Option<serde_json::Number>, blocked: std::collections::HashSet<String> },
    CodexCapture { path: PathBuf, command: Vec<String>, prompt: String },
    ClaudeTurnCanContinue { session_id: String, requested_ns: i64, boot_ns: i64, files: Vec<PathBuf> },
    ClineLocalSessionExists { session_id: String, database: PathBuf, sessions: PathBuf },
    VibeProjectionIsSubagent { data: Value },
    OpencodeSessionDatabase { data_home: String },
    OpencodeRecoveryTurnState { path: PathBuf, session_id: String, turn_id: String, boot_ns: i64 },
}

/// Answer one grouped recovery-helper request.
///
/// Parameters: operation - decoded helper and operands.
/// Returns: the helper result or the public path error.
pub fn recovery(operation: &RecoveryOperation) -> Result<Value, String> {
    eprintln!("operation=<redacted recovery request>");
    let result = match operation {
        RecoveryOperation::Lookup(request) => lookup::route(request),
        RecoveryOperation::Validate(request) => lookup::validate(request),
        RecoveryOperation::ClaudeMatch { project, rows } => lookup::claude(project,rows),
        RecoveryOperation::ClinePaths { cwd, home, settings } => lookup::cline(cwd,home,settings),
        RecoveryOperation::Rollouts { roots } => json!(discovery::files(roots)),
        RecoveryOperation::SelectLaunch { launch } => json!(discovery::select(launch)),
        RecoveryOperation::RolloutExists { root, id, command, prompt, since } => json!(discovery::exists(root, id, command, prompt.as_deref(), since.as_ref().and_then(serde_json::Number::as_f64))),
        RecoveryOperation::Recent { paths, since } => json!(discovery::recent(paths, since.as_ref().and_then(serde_json::Number::as_f64))),
        RecoveryOperation::ClaudeSessions { home, limit } => json!(discovery::claude(home, *limit)),
        RecoveryOperation::GrokCapture { root, since, blocked } => json!(capture::grok(root, since.as_ref().and_then(serde_json::Number::as_f64), blocked)?),
        RecoveryOperation::CodexCapture { path, command, prompt } => json!(capture::codex(path, command, prompt)),
        RecoveryOperation::ClaudeTurnCanContinue { session_id, requested_ns, boot_ns, files } => {
            json!(claude::turn_can_continue(session_id, *requested_ns, *boot_ns, files))
        }
        RecoveryOperation::ClineLocalSessionExists { session_id, database, sessions } => {
            json!(databases::cline_local_session_exists(session_id, database, sessions))
        }
        RecoveryOperation::VibeProjectionIsSubagent { data } => json!(vibe::projection_is_subagent(data)),
        RecoveryOperation::OpencodeSessionDatabase { data_home } => {
            json!(databases::opencode_session_database(data_home)?)
        }
        RecoveryOperation::OpencodeRecoveryTurnState { path, session_id, turn_id, boot_ns } => {
            json!(databases::opencode_recovery_turn_state(path, session_id, turn_id, *boot_ns))
        }
    };
    eprintln!("result=<redacted recovery result>");
    Ok(result)
}

/// The first moment that no CLI can have recorded.
const LATEST: f64 = 32_503_680_000.0;
/// One year in milliseconds; longer durations are damaged values.
const LONGEST_MS: f64 = 31_536_000_000.0;

static RATE_LIMIT: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?i)\b429\b|too many requests|rate[ _-]?limit|usage[ _-]?limit|quota exceeded|",
        r"insufficient (?:quota|credits)|(?:you['’]ve|you have) hit your (?:\S+\s+)?limit",
    ))
    .expect("the pattern is valid")
});

/// Read the active periods of one history file.
///
/// Parameters: kind - CLI kind; path - history; sidecars - its journals, if any.
/// Returns: the periods in recorded order, or why the file is unreadable.
pub fn source_spans(kind: &str, path: &Path, sidecars: &[PathBuf]) -> io::Result<Vec<Span>> {
    match kind {
        "claude" => claude::spans(path),
        "grok" => states::grok(path),
        "antigravity" => states::antigravity(path),
        "vibe" => vibe::spans(path, sidecars),
        "opencode" => databases::opencode(path).map_err(io::Error::other),
        _ => codex::spans(path),
    }
}

/// Read a plausible time.
///
/// Parameters: value - ISO text, seconds or milliseconds.
/// Returns: epoch seconds, or None for anything else.
fn timestamp(value: &Value) -> Option<f64> {
    crate::token_usage::timestamp(value).filter(|at| *at > 0.0 && *at < LATEST)
}

/// Read a plausible duration.
///
/// Parameters: value - milliseconds.
/// Returns: seconds, or None for anything else.
fn duration(value: &Value) -> Option<f64> {
    value.as_f64().filter(|ms| *ms > 0.0 && *ms < LONGEST_MS).map(|ms| ms / 1000.0)
}

use crate::pytext::truthy;

/// Write a field as plain text.
///
/// Parameters: value - JSON value.
/// Returns: its text, or None when it holds nothing.
fn text(value: &Value) -> Option<String> {
    truthy(value).then(|| value.as_str().map_or_else(|| value.to_string(), str::to_owned))
}

/// Name a file without its folder and extension.
///
/// Parameters: path - file.
/// Returns: the stem.
fn stem(path: &Path) -> String {
    path.file_stem().unwrap_or_default().to_string_lossy().into_owned()
}

/// Cut waits, which may overlap, out of one turn.
///
/// Parameters: identity - turn name; start - turn start; end - turn end; waits - times without work.
/// Returns: the remaining periods in order.
fn active_segments(identity: &str, start: f64, end: f64, mut waits: Vec<Wait>) -> Vec<Span> {
    waits.sort_by(|left, right| left.0.total_cmp(&right.0).then(left.1.total_cmp(&right.1)));
    let mut cursor = start;
    let mut spans = Vec::new();
    for (first, last) in waits {
        if first >= end {
            break;
        }
        if last <= cursor || last <= first {
            continue;
        }
        if first > cursor {
            spans.push((identity.to_owned(), cursor, first));
        }
        cursor = last;
    }
    if cursor < end {
        spans.push((identity.to_owned(), cursor, end));
    }
    spans
}

/// Tell whether a recorded error is a rate limit.
///
/// Parameters: record - error event.
/// Returns: true when its status, code or message says so.
fn is_quota_error(record: &Value) -> bool {
    const FIELDS: [&str; 7] =
        ["status", "statusCode", "status_code", "http_status_code", "code", "type", "message"];
    let mut parts: Vec<String> = Vec::new();
    for row in [record, &record["error"]] {
        parts.extend(FIELDS.iter().filter_map(|field| text(&row[*field])));
    }
    parts.extend(text(&record["codex_error_info"]));
    RATE_LIMIT.is_match(&parts.join(" "))
}

/// Times without work inside the turn being read.
#[derive(Default)]
struct Waits {
    /// Finished waits.
    closed: Vec<Wait>,
    /// Open questions by call, with the time they were asked.
    questions: std::collections::HashMap<String, f64>,
    /// Start of a rate limit without a known end.
    quota_since: Option<f64>,
}

impl Waits {
    /// Note a rate limit.
    ///
    /// Parameters: record - error event; at - its time.
    /// Returns: None.
    fn limited(&mut self, record: &Value, at: f64) {
        let delay = record.get("retry_in_ms").or_else(|| record.get("retryInMs")).and_then(duration);
        match delay {
            Some(delay) => self.closed.push((at, at + delay)),
            None => {
                self.quota_since.get_or_insert(at);
            }
        }
    }

    /// Note that work went on after a rate limit.
    ///
    /// Parameters: at - time of the first reply.
    /// Returns: None.
    fn resumed(&mut self, at: f64) {
        self.closed.extend(self.quota_since.take().map(|since| (since, at)));
    }

    /// Note the answer to a question.
    ///
    /// Parameters: call - call of the question; at - time of the answer.
    /// Returns: None.
    fn answered(&mut self, call: &str, at: f64) {
        self.closed.extend(self.questions.remove(call).map(|asked| (asked, at)));
    }

    /// Finish a turn and forget its waits.
    ///
    /// Parameters: end - end of the turn, which also ends every open wait.
    /// Returns: all waits of the turn.
    fn finish(&mut self, end: f64) -> Vec<Wait> {
        let Waits { mut closed, questions, quota_since } = std::mem::take(self);
        closed.extend(questions.into_values().chain(quota_since).map(|start| (start, end)));
        closed
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Overlapping, empty and late waits leave the right periods.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn waits_are_cut_out() {
        let waits = vec![(50.0, 60.0), (10.0, 30.0), (20.0, 25.0), (40.0, 40.0), (95.0, f64::INFINITY), (200.0, 300.0)];
        let spans = active_segments("a", 0.0, 100.0, waits);
        let times: Vec<Wait> = spans.into_iter().map(|(_, start, end)| (start, end)).collect();
        assert_eq!(times, [(0.0, 10.0), (30.0, 50.0), (60.0, 95.0)]);
    }

    /// Rate limits are told apart from other errors.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn quota_errors_are_recognized() {
        for (record, expected) in [
            (serde_json::json!({"status": 429}), true),
            (serde_json::json!({"error": {"message": "You’ve hit your weekly limit"}}), true),
            (serde_json::json!({"codex_error_info": "usage_limit_exceeded"}), true),
            (serde_json::json!({"status": 500, "message": "error 14290"}), false),
            (serde_json::json!({"error": "rate limit"}), false),
        ] {
            assert_eq!(is_quota_error(&record), expected, "{record}");
        }
    }
}
