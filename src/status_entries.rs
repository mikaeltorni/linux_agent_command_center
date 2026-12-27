//! Decide published identities and retain badges after terminals close.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::HashSet;

#[derive(Debug, Deserialize)]
pub struct Identity {
    token: String,
    queue: String,
}

#[derive(Debug, Deserialize)]
pub struct Agent {
    identity: Identity,
    note: String,
    active: bool,
    kind: String,
}

#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Terminal {
        identity: Identity,
        registry_id: String,
        name: String,
        live: String,
        observed: String,
        launch: String,
        phase: String,
        draft: bool,
    },
    Unlinked {
        agents: Vec<Agent>,
        seen: HashSet<String>,
    },
}

/// Prefer a tracker token to the queued identity before trimming whitespace.
/// Parameters: identity - tracker identifiers for one agent.
/// Returns: normalized tracker identity.
fn token(identity: &Identity) -> &str {
    eprintln!("identity=<private>");
    let result = strip(if identity.token.is_empty() {
        &identity.queue
    } else {
        &identity.token
    });
    eprintln!("result=<private>");
    result
}

/// Select each unseen linked or still active tracker record in original order.
/// Parameters: agents - tracker projections; seen - previously published keys.
/// Returns: retained indices and terminal-independent lifecycle fields.
fn retained(agents: Vec<Agent>, mut seen: HashSet<String>) -> Value {
    eprintln!("agents=<private> seen=<private>");
    let mut rows = Vec::new();
    for (index, agent) in agents.iter().enumerate() {
        let key = token(&agent.identity);
        let note = strip(&agent.note);
        if key.is_empty() || (note.is_empty() && !agent.active) || !seen.insert(key.to_owned()) {
            continue;
        }
        rows.push(json!([index, {
            "key": key, "run_token": key, "phase": "DONE", "phase_reason": "session-dead",
            "active_turn": false, "kind": strip(&agent.kind), "note_id": note
        }]));
    }
    eprintln!("result=<private rows>");
    Value::Array(rows)
}

/// Resolve lifecycle fields without reading provider data or updating poll state.
/// Parameters: query - typed live terminal facts or absent terminal candidates.
/// Returns: selected fields for one live row or a list of retained rows.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<private>");
    let result = match query {
        Query::Unlinked { agents, seen } => retained(agents, seen),
        Query::Terminal {
            identity,
            registry_id,
            name,
            live,
            observed,
            launch,
            phase,
            draft,
        } => {
            let tracked = token(&identity);
            let run = if !tracked.is_empty() {
                tracked
            } else if registry_id.is_empty() {
                strip(&name)
            } else {
                strip(&registry_id)
            };
            let effort = [&live, &observed, &launch]
                .into_iter()
                .find(|s| !s.is_empty())
                .unwrap_or(&launch);
            json!({
                "run_token": run, "key": if run.is_empty() { &name } else { run },
                "reasoning_effort": effort, "live_reasoning_effort": live,
                "has_draft": phase == "DRAFT" || draft
            })
        }
    };
    eprintln!("result=<private fields>");
    result
}
