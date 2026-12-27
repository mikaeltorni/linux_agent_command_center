//! Resolve rollout ownership without copying prompts or replacing live agent records.
use super::{flag, queue, text, Object};
use crate::{clock, workflow::activity::live::NATIVE};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::PathBuf;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Order {
        agents: Vec<Object>,
        active: bool,
    },
    Thread {
        filename: String,
    },
    Select {
        agents: Vec<Object>,
        query: Query,
    },
    Turn {
        agent: Object,
        turn: String,
        completed: String,
        ending: bool,
        interrupted: bool,
        family: bool,
        status: String,
    },
    Finish {
        jobs: Vec<(String, String)>,
        id: String,
    },
}

#[derive(Deserialize)]
pub struct Query {
    path: PathBuf,
    thread: String,
    kind: String,
    turn: String,
    cwd: Option<String>,
    bound: Option<usize>,
    launches: Vec<(String, PathBuf, String)>,
    home: PathBuf,
}

/// Order original indices so callers retain mutable records and stable ties.
/// Parameters: agents - borrowed agent fields, active - restrict to visible timers.
/// Returns: indices in console order.
pub(super) fn order(agents: &[&Object], active: bool) -> Vec<usize> {
    eprintln!("agents=<records> active={active}");
    let current = clock::now_micros();
    let mut result: Vec<_> = (0..agents.len())
        .filter(|&i| {
            let row = agents[i];
            !active
                || flag(row, "active_turn")
                || clock::parse_iso(text(row, "show_until"))
                    .is_some_and(|until| current - until < 3_000_000)
        })
        .collect();
    result.sort_by_key(|&i| {
        let row = agents[i];
        let timer = text(row, "active_started_at");
        if active && !timer.is_empty() {
            timer
        } else {
            text(row, "started_at")
        }
    });
    eprintln!("result={result:?}");
    result
}

/// Require a registered thread under the selected account's lexical sessions path.
/// Parameters: query - registry projection and rollout, row - tracked agent.
/// Returns: whether the feature belongs to this rollout.
fn owns(query: &Query, row: &Object) -> bool {
    eprintln!("query=<rollout> row=<agent>");
    let key = text(row, "feature_key");
    let result = !key.is_empty()
        && query.launches.iter().any(|(thread, home, feature)| {
            thread == &query.thread
                && feature == key
                && query.path.starts_with(home.join("sessions"))
        });
    eprintln!("result={result}");
    result
}

/// Prefer registered agents for native sessions and explicit bindings for old logs.
/// Parameters: agents - projected records, query - rollout and registry fields.
/// Returns: original index, legacy defaults or null for a foreign session.
fn select(agents: &[Object], query: &Query) -> Value {
    eprintln!("agents=<records> query=<rollout>");
    let mut indices = order(&agents.iter().collect::<Vec<_>>(), false);
    let result = if !query.thread.is_empty() {
        indices.retain(|&i| owns(query, &agents[i]));
        json!(indices
            .iter()
            .find(|&&i| !flag(&agents[i], "discovered"))
            .or(indices.last()))
    } else {
        indices.retain(|&i| text(&agents[i], "kind") == query.kind);
        let found = query
            .bound
            .filter(|i| indices.contains(i))
            .or_else(|| {
                indices.iter().rev().copied().find(|&i| {
                    !query.turn.is_empty()
                        && flag(&agents[i], "active_turn")
                        && text(&agents[i], "active_turn_id") == query.turn
                })
            })
            .or_else(|| {
                indices.iter().rev().copied().find(|&i| {
                    query
                        .cwd
                        .as_deref()
                        .is_some_and(|cwd| !cwd.is_empty() && text(&agents[i], "cwd") == cwd)
                })
            })
            .or_else(|| indices.last().copied());
        if let Some(i) = found {
            json!(i)
        } else {
            let (label, voice, dir) = match query.kind.as_str() {
                "qwen" => ("Local", "af_heart", ".codex-qwen"),
                "api" => ("API", "af_aoede", ".codex-api"),
                _ => ("Codex", "af_aoede", ".codex"),
            };
            json!({"label":label,"voice":voice,"codex_home":query.home.join(dir)})
        }
    };
    eprintln!("result=<owner>");
    result
}

/// Decide if the watcher should start, attach to or close a timer.
/// Parameters: agent - existing timer, turn - incoming ID, completed - previous ID,
/// ending - closing event, interrupted - interruption outcome, family - hook-capable provider,
/// status - attached job status.
/// Returns: a patch and action or null for a duplicate.
fn transition(
    agent: &Object,
    turn: &str,
    completed: &str,
    ending: bool,
    interrupted: bool,
    family: bool,
    status: &str,
) -> Value {
    eprintln!("agent=<timer> turn=<id> completed=<id> ending={ending} interrupted={interrupted} family={family} status={status}");
    let active = flag(agent, "active_turn");
    let id = text(agent, "active_turn_id");
    let result = if ending {
        if active || !id.is_empty() {
            json!(["end",{"active_turn":false,"session_completion_pending_hook":true,
                "session_completion_turn_id":if id.is_empty(){turn}else{id},"active_turn_id":"",
                "session_completion_status":u8::from(interrupted)}])
        } else {
            Value::Null
        }
    } else if !turn.is_empty() && ((active && id == turn) || completed == turn) {
        Value::Null
    } else if family && active && id.is_empty() {
        json!(["bind",{"active_turn_id":turn}])
    } else {
        let mut patch = json!({"active_turn":true,"active_turn_id":turn,"show_until":null});
        if matches!(status, "done" | "failed" | "cancelled") {
            patch["queue_id"] = json!("");
        }
        json!(["start", patch])
    };
    eprintln!("result=<timer patch>");
    result
}

/// Route a typed observation from the watcher.
/// Parameters: operation - projected tracker request.
/// Returns: the selection or state change for the Python callback.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<tracker>");
    let result = match operation {
        Operation::Order { agents, active } => {
            json!(order(&agents.iter().collect::<Vec<_>>(), active))
        }
        Operation::Thread { filename } => {
            json!(NATIVE.captures(&filename).map(|c| c[1].to_owned()))
        }
        Operation::Select { agents, query } => select(&agents, &query),
        Operation::Turn {
            agent,
            turn,
            completed,
            ending,
            interrupted,
            family,
            status,
        } => transition(
            &agent,
            &turn,
            &completed,
            ending,
            interrupted,
            family,
            &status,
        ),
        Operation::Finish { jobs, id } => json!(jobs
            .iter()
            .position(|(key, status)| key == &id && queue::busy(status))),
    };
    eprintln!("result=<tracker decision>");
    json!({"result":result,"events":[]})
}
