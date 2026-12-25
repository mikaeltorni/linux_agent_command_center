//! Reports in the line logs of Codex, Claude and Grok.

use super::tail::Log;
use super::{positive, timestamp, Project, Usage};
use memchr::memmem;
use serde::Deserialize;
use serde_json::Value;
use std::collections::HashMap;

/// A log whose reports can be summed.
pub trait UsageLog: Log {
    /// Sum the reports read so far.
    ///
    /// Parameters: none.
    /// Returns: the usage.
    fn usage(&self) -> Usage;
}

/// Read a JSON line, replacing damaged characters when needed.
///
/// Parameters: line - text; markers - words of which one must appear.
/// Returns: the record, or None for other lines.
pub fn record<T: for<'a> Deserialize<'a>>(line: &[u8], markers: &[&str]) -> Option<T> {
    if !markers.iter().any(|marker| memmem::find(line, marker.as_bytes()).is_some()) {
        return None;
    }
    match std::str::from_utf8(line) {
        Ok(text) => serde_json::from_str(text).ok(),
        Err(_) => serde_json::from_str(&String::from_utf8_lossy(line)).ok(),
    }
}

/// A line of a Codex session.
#[derive(Deserialize)]
struct CodexLine {
    #[serde(default, rename = "type")]
    kind: Value,
    #[serde(default)]
    timestamp: Value,
    payload: CodexPayload,
}

/// The fields of a Codex event that matter here.
#[derive(Deserialize)]
struct CodexPayload {
    #[serde(default, rename = "type")]
    kind: Value,
    #[serde(default)]
    cwd: Value,
    #[serde(default)]
    info: Value,
}

/// Running counters of one Codex session, turned into differences.
pub struct Codex {
    since: f64,
    usage: Usage,
    project: Project,
    directory: String,
    total: i64,
    output: Option<i64>,
}

impl Codex {
    /// Start an empty session.
    ///
    /// Parameters: since - start of the longest rate window.
    /// Returns: the log.
    pub fn new(since: f64) -> Self {
        Self { since, usage: Usage::default(), project: Project::default(), directory: String::new(), total: 0, output: None }
    }
}

impl Log for Codex {
    fn line(&mut self, line: &[u8]) {
        let Some(CodexLine { kind, timestamp: time, payload }) = record(line, &["token_count", "turn_context", "session_meta"]) else { return };
        if kind == "session_meta" || kind == "turn_context" {
            if let Some(directory) = payload.cwd.as_str().filter(|directory| !directory.is_empty()) {
                self.directory = directory.to_string();
            }
        }
        if kind != "event_msg" || payload.kind != "token_count" || !payload.info.is_object() {
            return;
        }
        let Some(at) = timestamp(&time) else { return };
        let count = |value: &Value| value.as_i64().filter(|count| *count >= 0);
        let totals = &payload.info["total_token_usage"];
        // A counter that shrank was restarted.
        let total_change = count(&totals["total_tokens"]).map(|total| {
            let change = if total >= self.total { total - self.total } else { total };
            self.total = total;
            change
        });
        let output_change = count(&totals["output_tokens"]).map(|output| {
            let change = self.output.filter(|before| output >= *before).map_or(output, |before| output - before);
            self.output = Some(output);
            change
        });
        let last = &payload.info["last_token_usage"];
        let generated = count(&last["output_tokens"])
            .or_else(|| count(&last["reasoning_output_tokens"]))
            .or(output_change)
            .unwrap_or_else(|| if self.output.is_none() { total_change.unwrap_or(0) } else { 0 });
        let processed = total_change.unwrap_or(generated);
        if generated > 0 || processed > 0 {
            self.usage.add(at, generated, processed, self.project.of(&self.directory), self.since);
        }
    }
}

impl UsageLog for Codex {
    fn usage(&self) -> Usage {
        self.usage.clone()
    }
}

/// A line of a Claude transcript.
#[derive(Deserialize)]
struct ClaudeLine {
    #[serde(default)]
    timestamp: Value,
    #[serde(default, rename = "sessionId")]
    session: Value,
    #[serde(default)]
    cwd: Value,
    message: ClaudeMessage,
}

/// The fields of a Claude message that matter here.
#[derive(Deserialize)]
struct ClaudeMessage {
    #[serde(default)]
    id: Value,
    #[serde(default)]
    usage: Value,
}

/// The largest report of every Claude message; a message is logged several times.
pub struct Claude {
    since: f64,
    project: Project,
    messages: HashMap<(String, String), (f64, i64, String)>,
}

impl Claude {
    /// Start an empty transcript.
    ///
    /// Parameters: since - start of the longest rate window.
    /// Returns: the log.
    pub fn new(since: f64) -> Self {
        Self { since, project: Project::default(), messages: HashMap::new() }
    }
}

/// Write an identifier as text.
///
/// Parameters: value - JSON value.
/// Returns: its text, or None when it is empty.
fn identifier(value: &Value) -> Option<String> {
    super::filled(value).then(|| value.as_str().map_or_else(|| value.to_string(), str::to_string))
}

impl Log for Claude {
    fn line(&mut self, line: &[u8]) {
        let Some(ClaudeLine { timestamp: time, session, cwd, message }) = record(line, &["\"usage\""]) else { return };
        let Some(id) = identifier(&message.id) else { return };
        let fields = ["input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"];
        let tokens = fields.iter().map(|field| positive(&message.usage[*field])).sum();
        let Some(at) = timestamp(&time).filter(|_| tokens > 0) else { return };
        let key = (identifier(&session).unwrap_or_default(), id);
        if self.messages.get(&key).is_none_or(|known| tokens > known.1) {
            let project = self.project.of(cwd.as_str().unwrap_or_default()).to_string();
            self.messages.insert(key, (at, tokens, project));
        }
    }
}

impl UsageLog for Claude {
    fn usage(&self) -> Usage {
        let mut usage = Usage::default();
        for (at, tokens, project) in self.messages.values() {
            usage.add(*at, *tokens, *tokens, project, self.since);
        }
        usage
    }
}

/// A line of the Grok log.
#[derive(Deserialize)]
struct GrokLine {
    #[serde(default)]
    msg: Value,
    #[serde(default)]
    ts: Value,
    #[serde(default)]
    timestamp: Value,
    #[serde(default)]
    ctx: Value,
}

/// Finished Grok requests.
pub struct Grok {
    since: f64,
    usage: Usage,
}

impl Grok {
    /// Start an empty log.
    ///
    /// Parameters: since - start of the longest rate window.
    /// Returns: the log.
    pub fn new(since: f64) -> Self {
        Self { since, usage: Usage::default() }
    }
}

impl Log for Grok {
    fn line(&mut self, line: &[u8]) {
        let Some(GrokLine { msg, ts, timestamp: time, ctx }) = record(line, &["inference_done"]) else { return };
        if msg != "shell.turn.inference_done" {
            return;
        }
        let tokens = positive(&ctx["completion_tokens"]) + positive(&ctx["reasoning_tokens"]);
        // The cached part is already in prompt_tokens.
        let processed = tokens + positive(&ctx["prompt_tokens"]);
        let time = if super::filled(&ts) { ts } else { time };
        if let Some(at) = timestamp(&time).filter(|_| processed > 0) {
            self.usage.add(at, tokens, processed, "", self.since);
        }
    }
}

impl UsageLog for Grok {
    fn usage(&self) -> Usage {
        self.usage.clone()
    }
}
