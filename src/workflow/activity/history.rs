//! Recover the last native turn without replaying notifications or previous prompts.
use super::{continuation, goal, prompt};
use serde::Serialize;
use serde_json::{json, Value};
use std::fs::File;
use std::io::{self, BufRead, BufReader};
use std::path::Path;

#[derive(Default, Serialize)]
struct History {
    cwd: String,
    start: Option<(String, String, bool)>,
    end: Option<String>,
    outcome: String,
    mode: String,
    requested_ns: i64,
    prompt_at: f64,
    text: String,
    offset: u64,
    #[serde(skip)]
    new_goal: bool,
}

/// Decode timestamps that explicitly identify a time zone.
/// Parameters: stamp - native ISO timestamp.
/// Returns: seconds since the epoch for a zoned event.
fn zoned(stamp: &str) -> Option<f64> {
    eprintln!("stamp=<event timestamp>");
    let result = stamp
        .get(10..)
        .filter(|time| time.ends_with('Z') || time.contains(['+', '-']))
        .and_then(|_| crate::clock::parse_iso(stamp))
        .map(|micros| micros as f64 / 1e6);
    eprintln!("result={result:?}");
    result
}

impl History {
    /// Start a turn, retaining the original request time on automatic continuation.
    /// Parameters: self - recovered state; item - native start record.
    /// Returns: None.
    fn begin(&mut self, item: &Value) {
        eprintln!("self=<history> item=<start event>");
        let payload = &item["payload"];
        let resume = continuation(payload) && !self.new_goal;
        self.new_goal = false;
        self.start = Some((
            payload["turn_id"].as_str().unwrap_or_default().into(),
            item["timestamp"].as_str().unwrap_or_default().into(),
            resume,
        ));
        self.mode = if resume { "continue" } else { "task" }.into();
        self.prompt_at = 0.0;
        self.text.clear();
        self.end = None;
        if !resume {
            if let Some(seconds) = crate::token_usage::timestamp(&item["timestamp"]) {
                self.requested_ns = (seconds * 1e9) as i64;
            }
        }
        eprintln!("result=None");
    }

    /// Apply a prompt or goal only to its matching open turn.
    /// Parameters: self - recovered state; item - rollout record; at - event time in seconds.
    /// Returns: None.
    fn input(&mut self, item: &Value, at: f64) {
        eprintln!("self=<history> item=<private input> at={at}");
        if item["payload"]["type"] == "thread_goal_updated" {
            if let Value::String(objective) = goal(item, at as i64) {
                if self.start.is_some() && self.end.is_none() {
                    self.mode = "task".into();
                    self.text = objective;
                    self.prompt_at = at;
                } else {
                    self.new_goal = true;
                }
            }
        } else if let Some((turn, _, _)) = &self.start {
            if self.end.is_none() {
                let activity = prompt(item, turn);
                if let (Some(mode), Some(text)) = (activity[0].as_str(), activity[1].as_str()) {
                    self.mode = mode.into();
                    self.text = text.into();
                    self.prompt_at = at;
                }
            }
        }
        eprintln!("result=None");
    }

    /// Fold a single record in file order, ignoring unrelated turn completions.
    /// Parameters: self - recovered state; item - decoded JSON record.
    /// Returns: None.
    fn apply(&mut self, item: &Value) {
        eprintln!("self=<history> item=<private record>");
        let payload = &item["payload"];
        let kind = payload["type"].as_str().unwrap_or_default();
        match (item["type"].as_str(), kind) {
            (Some("session_meta" | "turn_context"), _) => {
                if let Some(cwd) = payload["cwd"].as_str().filter(|s| !s.is_empty()) {
                    self.cwd = cwd.into();
                }
            }
            (Some("event_msg"), "task_started") => self.begin(item),
            (Some("event_msg"), "turn_aborted" | "task_complete") => {
                let turn = &payload["turn_id"];
                if self
                    .start
                    .as_ref()
                    .is_some_and(|(id, _, _)| turn.is_null() || turn == "" || turn == id)
                {
                    self.end = Some(item["timestamp"].as_str().unwrap_or_default().into());
                    self.outcome = if kind == "turn_aborted" {
                        "Interrupted"
                    } else {
                        "Complete"
                    }
                    .into();
                }
            }
            (Some("event_msg"), "thread_goal_updated" | "user_message")
            | (Some("response_item"), "message") => {
                if let Some(at) = item["timestamp"].as_str().and_then(zoned) {
                    self.input(item, at);
                }
            }
            _ => {}
        }
        eprintln!("result=None");
    }
}

/// Read one exact rollout and report the byte offset consumed from that same handle.
/// Parameters: path - rollout selected by registry identity and account home.
/// Returns: latest turn state or a file access failure.
fn read(path: &Path) -> io::Result<History> {
    eprintln!("path=<private rollout>");
    let mut reader = BufReader::new(File::open(path)?);
    let mut state = History::default();
    let mut line = Vec::new();
    loop {
        line.clear();
        let size = reader.read_until(b'\n', &mut line)?;
        if size == 0 {
            break;
        }
        state.offset += size as u64;
        if let Ok(item) = serde_json::from_slice::<Value>(&line) {
            state.apply(&item);
        }
    }
    eprintln!("result=<recovered history>");
    Ok(state)
}

/// Preserve a per-file failure so recovery can proceed with other launchers.
/// Parameters: path - verified native transcript location.
/// Returns: recovered state or an error description.
pub(super) fn recover(path: &Path) -> Value {
    eprintln!("path=<private rollout>");
    let result = match read(path) {
        Ok(state) => json!(state),
        Err(error) => json!({"error":error.to_string()}),
    };
    eprintln!("result=<private recovery>");
    result
}
