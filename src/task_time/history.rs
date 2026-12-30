//! Prepare a bounded provider read, then atomically apply its evidence.
use crate::monitor_trace as eprintln;
use super::{inputs, store, Completed, Labels, Plan};
use crate::{clock, workflow::checkpoint};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

/// Identify the same task across live observations and historical imports.
/// Parameters: sample - native identity; scope - fingerprint of planned work.
/// Returns: a stable database key.
pub(super) fn key(sample: &str, scope: &str) -> String {
    eprintln!("sample=<private> scope={scope}");
    let result = format!("history:{sample}:{scope}");
    eprintln!("result=<private key>");
    result
}

/// Distinguish personal plans from shared project files.
/// Parameters: source - absolute workflow path.
/// Returns: whether the plan can supply a training sample.
pub(super) fn personal(source: &Path) -> bool {
    eprintln!("source={source:?}");
    let result = source.file_name().is_some_and(|name| name != "workflow.md");
    eprintln!("{result}");
    result
}

#[derive(Debug, Deserialize)]
pub struct Candidate {
    source: PathBuf,
    sample: String,
    created: String,
    plan: Plan,
}

/// Resolve the current submission window and skip fully labelled history.
/// Parameters: store - open timing history; candidate - private plan and session metadata.
/// Returns: provider read bounds and sample metadata, or null when no read is needed.
pub(super) fn prepare(store: &store::Store, candidate: Candidate) -> rusqlite::Result<Value> {
    eprintln!("store=<history> candidate=<private>");
    let Candidate {
        source,
        sample,
        created,
        plan,
    } = candidate;
    let mut result = Value::Null;
    let has_subagents = !crate::workflow::agent_plans(&source).is_empty()
        || plan
            .actions
            .iter()
            .any(|action| !action.agent.is_empty() && action.agent != super::schedule::PARENT_AGENT);
    if !has_subagents {
        if let Some(created) = clock::parse_iso(&created).filter(|_| personal(&source) && plan.finished)
        {
            let key = key(&sample, &plan.scope);
            let known = store::effort(store.reader(), &key)?;
            if known.as_deref().unwrap_or_default().is_empty() {
                let request = checkpoint::read_request(&source);
                let start = request
                    .as_ref()
                    .map(|r| (r.requested_at as f64 / 1000.).round_ties_even() as i64)
                    .unwrap_or(created)
                    .max(created);
                result = json!({"start":start,"turn":request.and_then(|r| r.turn_id).unwrap_or_default(),
                    "read":known.is_none(),"key":key,"units":if plan.has_steps {plan.total} else {1},
                    "per_task":!plan.has_steps});
            }
        }
    }
    eprintln!("result=<read window>");
    Ok(result)
}

#[derive(Debug, Deserialize)]
pub struct Evidence {
    key: String,
    units: i64,
    per_task: bool,
    labels: Labels,
    intervals: Vec<(i64, i64)>,
    cutoff: i64,
}

/// Preserve existing durations, including when another process imported during the read.
/// Parameters: db - transaction; evidence - relative provider intervals and task dimensions.
/// Returns: whether a new sample was recorded.
pub(super) fn apply(db: &rusqlite::Connection, evidence: Evidence) -> rusqlite::Result<bool> {
    eprintln!("db=<transaction> evidence=<private>");
    let Evidence {
        key,
        units,
        per_task,
        labels,
        intervals,
        cutoff,
    } = evidence;
    let result = match store::effort(db, &key)? {
        Some(known) => {
            if known.is_empty() && !labels.effort.is_empty() {
                store::relabel(db, &key, &labels.model, &labels.effort)?;
            }
            false
        }
        None => {
            let seconds = inputs::seconds(intervals, cutoff);
            inputs::valid_sample(&key, seconds, units)
                && store::record(
                    db,
                    &Completed {
                        key,
                        units,
                        per_task,
                        labels,
                        seconds,
                    },
                )?
        }
    };
    eprintln!("{result}");
    Ok(result)
}
