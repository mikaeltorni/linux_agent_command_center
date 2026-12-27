//! Select the owner of a watched rollout and plan changes to one tracked turn.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::path::PathBuf;

#[derive(Deserialize)]
struct Candidate {
    feature: String,
    discovered: bool,
    kind: String,
    turn: String,
    cwd: String,
    bound: bool,
}

#[derive(Deserialize)]
pub struct Selection {
    path: PathBuf,
    session: String,
    roots: Vec<(String, PathBuf, String)>,
    candidates: Vec<Candidate>,
    kind: String,
    turn: String,
    cwd: String,
    home: PathBuf,
}

impl Selection {
    /// Match exact account and conversation ownership before legacy fallback.
    /// Parameters: self - projected registry roots and ordered tracked agents.
    /// Returns: an agent index, stale binding indicator or fallback speech labels.
    pub(super) fn select(self) -> Value {
        eprintln!("self=<private>");
        let agents = self.candidates;
        let result = if !self.session.is_empty() {
            let features: BTreeSet<_> = self
                .roots
                .into_iter()
                .filter(|(id, root, key)| {
                    *id == self.session && !key.is_empty() && self.path.starts_with(root)
                })
                .map(|(_, _, key)| key)
                .collect();
            let matches = agents
                .iter()
                .enumerate()
                .filter(|(_, row)| features.contains(&row.feature));
            let index = matches
                .clone()
                .find(|(_, row)| !row.discovered)
                .or_else(|| matches.last())
                .map(|(i, _)| i);
            json!({"index":index,"foreign":index.is_none()})
        } else {
            let same = agents
                .iter()
                .enumerate()
                .filter(|(_, row)| row.kind == self.kind);
            let index = same
                .clone()
                .find(|(_, row)| row.bound)
                .or_else(|| {
                    same.clone()
                        .rev()
                        .find(|(_, row)| !self.turn.is_empty() && row.turn == self.turn)
                })
                .or_else(|| {
                    same.clone()
                        .rev()
                        .find(|(_, row)| !self.cwd.is_empty() && row.cwd == self.cwd)
                })
                .or_else(|| same.last())
                .map(|(i, _)| i);
            let (label, voice, folder) = match self.kind.as_str() {
                "qwen" => ("Local", "af_heart", ".codex-qwen"),
                "api" => ("API", "af_aoede", ".codex-api"),
                _ => ("Codex", "af_aoede", ".codex"),
            };
            json!({"index":index,"fallback":{"label":label,"voice":voice,"codex_home":self.home.join(folder)}})
        };
        eprintln!("result=<private>");
        result
    }
}

#[derive(Deserialize)]
pub struct Change {
    completing: bool,
    active: bool,
    current: String,
    turn: String,
    last: String,
    family: bool,
    outcome: String,
    job: String,
    jobs: Vec<(String, String)>,
}

impl Change {
    /// Preserve hook timers and suppress duplicate starts and completions.
    /// Parameters: self - matched agent, turn context and queue identities.
    /// Returns: optional state patch with a hook binding or accepted transition.
    pub(super) fn plan(self) -> Value {
        eprintln!("self=<private>");
        let result = if self.completing {
            if !self.active && self.current.is_empty() {
                Value::Null
            } else {
                let id = if self.current.is_empty() {
                    self.turn
                } else {
                    self.current
                };
                json!({"set":{"active_turn":false,"session_completion_pending_hook":true,
                    "session_completion_turn_id":id,"active_turn_id":"",
                    "session_completion_status":u8::from(self.outcome=="Interrupted")}})
            }
        } else if !self.turn.is_empty()
            && (self.last == self.turn || self.active && self.current == self.turn)
        {
            Value::Null
        } else if self.family && self.active && self.current.is_empty() {
            json!({"bind":true,"set":{"active_turn_id":self.turn}})
        } else {
            let mut fields =
                json!({"active_turn":true,"active_turn_id":self.turn,"show_until":null});
            if !self.job.is_empty()
                && self
                    .jobs
                    .iter()
                    .find(|(id, _)| *id == self.job)
                    .is_some_and(|(_, status)| {
                        matches!(status.as_str(), "done" | "failed" | "cancelled")
                    })
            {
                fields["queue_id"] = json!("");
            }
            json!({"set":fields,"remove":["session_completion_pending_hook","session_completion_turn_id"]})
        };
        eprintln!("result=<turn patch>");
        result
    }
}

/// Find the first pending queue item closed by a session event.
/// Parameters: job - selected queue id; jobs - ordered identifiers and statuses.
/// Returns: matching index or none.
pub(super) fn finish(job: String, jobs: Vec<(String, String)>) -> Value {
    eprintln!("job=<private> jobs=<private>");
    let result = jobs.iter().position(|(id, status)| {
        !job.is_empty() && id == &job && matches!(status.as_str(), "queued" | "running")
    });
    eprintln!("{result:?}");
    json!(result)
}
