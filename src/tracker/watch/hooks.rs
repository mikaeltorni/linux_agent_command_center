//! Decide which lifecycle hook owns a turn before changing its record.
use super::turn;
use crate::clock::parse_iso;
use crate::tracker::{flag, text, Object};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
pub struct Completion {
    job: String,
    token: String,
    turn: String,
    feature: Option<String>,
    fallback: bool,
    failed: bool,
    agents: Vec<Object>,
    jobs: Vec<(String, String)>,
}

impl Completion {
    /// Match the first eligible active or retired launcher and pending queue item.
    /// Parameters: self - selectors and minimal ordered launcher and queue snapshots.
    /// Returns: independent queue and launcher decisions, retaining stale matches.
    pub(super) fn resolve(self) -> Value {
        eprintln!("self=<private>");
        let index = self.agents.iter().position(|row| {
            let selected = (!self.job.is_empty() && text(row, "queue_id") == self.job)
                || (!self.token.is_empty() && text(row, "token") == self.token);
            selected
                && self.feature.as_ref().is_none_or(|feature| {
                    !flag(row, "feature_key") || text(row, "feature_key") == feature
                })
        });
        let mut result = index.map_or_else(|| json!({}), |i| self.transition(&self.agents[i]));
        result["index"] = json!(index);
        result["job"] = turn::finish(self.job, self.jobs);
        result["status"] = json!(if self.failed { "failed" } else { "done" });
        eprintln!("result=<completion>");
        result
    }

    /// Reject mismatched pending or stale turns without consuming the hook.
    /// Parameters: self - end hook; row - selected launcher snapshot.
    /// Returns: rejection reason or state changes for an accepted end.
    fn transition(&self, row: &Object) -> Value {
        eprintln!("self=<private> row=<private>");
        let pending = flag(row, "session_completion_pending_hook");
        let current = if pending && !flag(row, "active_turn_id") {
            text(row, "session_completion_turn_id")
        } else {
            text(row, "active_turn_id")
        };
        let result = if self.fallback && (!pending || self.turn != current) {
            json!({"ignore":"fallback"})
        } else if !flag(row, "active_turn") && !pending {
            json!({"ignore":"inactive"})
        } else if !self.turn.is_empty() && !current.is_empty() && self.turn != current {
            json!({"ignore":"stale","current":current})
        } else {
            let completed = if self.turn.is_empty() {
                current
            } else {
                &self.turn
            };
            json!({"stamp":!pending,
              "set":{"active_turn":false,"active_turn_id":"","last_completed_hook_turn_id":completed},
              "remove":["opencode_input_requests","session_completion_pending_hook",
                        "session_completion_turn_id","session_completion_status"]})
        };
        eprintln!("result=<turn>");
        result
    }
}

#[derive(Deserialize)]
pub struct Input {
    kind: String,
    active: bool,
    current: Option<String>,
    turn: String,
    request: String,
    event: String,
    requests: Object,
}

impl Input {
    /// Track foreground OpenCode input without touching requests on another turn.
    /// Parameters: self - foreground turn and projected outstanding requests.
    /// Returns: updated requests or null when the event is stale.
    pub(super) fn resolve(mut self) -> Value {
        eprintln!("self=<private>");
        let result = if self.kind == "opencode"
            && self.active
            && self.current.as_ref() == Some(&self.turn)
        {
            if self.event == "waiting" {
                self.requests.insert(self.request, Value::Bool(true));
            } else {
                self.requests.remove(&self.request);
            }
            Value::Object(self.requests)
        } else {
            Value::Null
        };
        eprintln!("result=<requests>");
        result
    }
}

#[derive(Deserialize)]
pub struct Outcome {
    fallback: bool,
    failed: bool,
    goal: bool,
    started: Option<String>,
    aborted: Option<String>,
}

impl Outcome {
    /// Distinguish an interrupted turn from a nonzero hook with normal speech.
    /// Parameters: self - completion source, goal check and native timestamps.
    /// Returns: optional workflow outcome and speech suppression reason.
    pub(super) fn resolve(self) -> Value {
        eprintln!("self=<private>");
        let started = self.started.as_deref().and_then(parse_iso);
        let aborted = self.aborted.as_deref().and_then(parse_iso);
        let interrupted = (self.fallback && self.failed)
            || aborted.is_some_and(|end| started.is_none_or(|start| start <= end));
        let result = if self.goal {
            json!({"suppress":"active goal"})
        } else {
            json!({"outcome":if interrupted || self.failed {"Interrupted"} else {"Complete"},
                   "suppress":interrupted.then_some("interrupted turn")})
        };
        eprintln!("{result}");
        result
    }
}
