//! Decide whether login may continue a saved workflow and which native evidence it needs.
use crate::workflow::checkpoint::{read_completion, read_request, Completion, Request};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::PathBuf;

#[derive(Deserialize)]
pub struct Login {
    plan: Option<PathBuf>,
    kind: String,
    kinds: Vec<String>,
    providers: Vec<String>,
    runtime: String,
    saved: Option<String>,
    transferred: bool,
    boot: i64,
}

/// Verify that login owns an unfinished request from the preceding boot.
/// Parameters: login - bookmark identity, approved plan and boot time.
/// Returns: eligible request and its matching interruption, otherwise None.
fn eligible(login: &Login) -> Option<(Request, Option<Completion>)> {
    eprintln!("login=<redacted bookmark>");
    let owned = login.kinds.contains(&login.kind)
        && login.kind != "codex"
        && !login.runtime.is_empty()
        && login.saved.as_ref() == Some(&login.runtime)
        && !login.transferred;
    let result = login
        .plan
        .as_ref()
        .filter(|_| owned)
        .and_then(|path| read_request(path))
        .filter(|r| {
            r.requested_at < login.boot
                && r.boot_continuation < login.boot
                && r.mode.as_deref() != Some("question")
                && !r.awaiting_input
        })
        .and_then(|request| {
            let end = login
                .plan
                .as_ref()
                .and_then(|path| read_completion(path))
                .filter(|c| c.requested_at == request.requested_at);
            end.as_ref()
                .is_none_or(|c| c.outcome == "Interrupted")
                .then_some((request, end))
        });
    eprintln!("result=<redacted workflow>");
    result
}

/// Select native evidence for a request without changing its checkpoints.
/// Parameters: login - provider, identity, plan and boot time.
/// Returns: recovery facts and any shutdown timestamp requiring journal evidence, or null.
pub(super) fn begin(login: Login) -> Value {
    eprintln!("login=<redacted bookmark>");
    let result = eligible(&login).map_or(Value::Null, |(request, end)| {
        let ended = end.is_some();
        let interruption = end.filter(|c| c.completed_at < login.boot);
        let confirmed = interruption.as_ref().is_some_and(|c| c.shutdown_interrupted);
        let journal = interruption.filter(|_| !confirmed).map(|c| c.completed_at);
        let provider = if login.providers.contains(&login.kind) { "rollout" } else { &login.kind };
        json!({"provider":provider, "boot":login.boot, "requested":request.requested_at,
            "turn":request.turn_id.unwrap_or_default(), "ended":ended, "confirmed":confirmed, "journal":journal})
    });
    eprintln!("result=<redacted recovery facts>");
    result
}

#[derive(Deserialize)]
pub struct Evidence {
    provider: String,
    boot: i64,
    requested: i64,
    turn: String,
    ended: bool,
    confirmed: bool,
    state: Option<String>,
    ended_at: Option<i64>,
    rollout: Option<(String, serde_json::Number, String, i64)>,
    goal: Option<bool>,
    now: i64,
}

/// Check whether the active provider turn belongs to the saved workflow.
/// Parameters: evidence - checkpoint identity and the latest provider turn.
/// Returns: eligible rollout state, start and end times when present.
fn rollout(evidence: &Evidence) -> Option<(&str, i64, i64)> {
    eprintln!("evidence=<private turn>");
    let result = evidence
        .rollout
        .as_ref()
        .and_then(|(id, start, event, end)| {
            let at = (start.as_f64()? * 1e9) as i64;
            let state = match event.as_str() {
                "task_started" => "open",
                "turn_aborted" => "interrupted",
                _ => "",
            };
            ((evidence.turn.is_empty() || &evidence.turn == id) && 0 < at && at < evidence.boot)
                .then_some((state, at, *end))
        });
    eprintln!("result={result:?}");
    result
}

/// Determine whether the workflow permits reopening a native turn.
/// Parameters: evidence - matched completion and shutdown facts.
/// Returns: whether the turn remains resumable.
fn resumable(evidence: &Evidence) -> bool {
    eprintln!("evidence=<private workflow>");
    let result = !evidence.ended || evidence.confirmed;
    eprintln!("{result}");
    result
}

/// Decide if an open or interrupted turn warrants a continuation.
/// Parameters: evidence - workflow facts; state - native state; start - earliest relevant time; end - abort time.
/// Returns: instruction to prompt, inspect the shutdown journal, or leave the session idle.
fn native(evidence: &Evidence, state: &str, start: i64, end: i64) -> Value {
    eprintln!("evidence=<private workflow> state={state} start={start} end={end}");
    let result = match state {
        "open" if resumable(evidence) => json!(["prompt"]),
        "interrupted" if start <= end && end < evidence.boot => {
            if evidence.confirmed {
                json!(["prompt"])
            } else {
                json!(["journal", end])
            }
        }
        _ => json!(["idle"]),
    };
    eprintln!("{result}");
    result
}

/// Choose the continuation effect after the provider's history has been read.
/// Parameters: evidence - workflow facts and optional provider response.
/// Returns: operation for the pane adapter and any required operand.
pub(super) fn decide(evidence: Evidence) -> Value {
    eprintln!("evidence=<private workflow>");
    let state = evidence.state.as_deref().unwrap_or_default();
    let end = evidence.ended_at.unwrap_or_default();
    let open = resumable(&evidence);
    let result = match evidence.provider.as_str() {
        "vibe" => match state {
            "complete" if evidence.requested <= end && end <= evidence.now => {
                json!(["finish", end])
            }
            "prompt" => json!(["prompt"]),
            "open" if open => json!(["watch", evidence.turn]),
            _ => json!(["idle"]),
        },
        "grok" if state == "shutdown" => json!(["prompt"]),
        "grok" | "opencode" => native(&evidence, state, evidence.requested, end),
        "rollout" => match rollout(&evidence) {
            Some(_) if evidence.goal.is_none() => json!(["goal"]),
            Some((state, start, end)) if evidence.goal == Some(false) => {
                native(&evidence, state, start.max(evidence.requested), end)
            }
            _ => json!(["idle"]),
        },
        "claude" if open => json!(["claude"]),
        _ if open => json!(["prompt"]),
        _ => json!(["idle"]),
    };
    eprintln!("result=<private recovery action>");
    result
}
