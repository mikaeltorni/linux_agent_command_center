//! Reuse unchanged observations between one-second timing ticks.
use crate::monitor_trace as eprintln;
use super::{forecast, history, observe, store::Store, Task};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::Path;
use std::time::Duration;

#[derive(Debug, Deserialize)]
struct Entry {
    index: usize,
    name: String,
    source: String,
    stage: String,
    task: Task,
}

#[derive(Debug, Deserialize)]
pub struct Poll {
    now: f64,
    previous: Option<f64>,
    cache: Value,
    entries: Vec<Entry>,
}

/// Forecast or learn a single task on the caller's shared connection.
/// Parameters: store - open timing history; task - plan with optional observation.
/// Returns: remaining work and calibration details.
pub(super) fn estimate(store: &mut Store, task: &Task) -> rusqlite::Result<Value> {
    eprintln!("store=<history> task=<private>");
    let result = match &task.sight {
        Some(sight) => store.write(|db| observe::observe(db, task, sight))?,
        None => forecast::estimate(store.reader(), &task.plan, &task.labels, task.seen.clone())?,
    };
    eprintln!("result=<forecast>");
    Ok(result)
}

/// Reuse matching forecasts, opening the database only on the first miss.
/// Parameters: path - timing database; timeout - lock wait; poll - observed plans and previous tick.
/// Returns: indexed forecasts, per-plan lookup and next cache.
pub(super) fn update(path: &Path, timeout: Duration, poll: Poll) -> rusqlite::Result<Value> {
    eprintln!("path={path:?} timeout={timeout:?} poll=<private>");
    let Poll {
        now,
        previous,
        cache,
        entries,
    } = poll;
    let tick = previous
        .filter(|at| (0.0..1.0).contains(&(now - at)))
        .unwrap_or(now);
    let reuse = previous == Some(tick);
    let mut store = None;
    let mut plans = json!({});
    let mut next = json!({});
    let mut rows = Vec::new();
    for entry in entries {
        let Entry {
            index,
            name,
            source,
            stage,
            mut task,
        } = entry;
        let plan = &task.plan;
        let active_lanes: Vec<(&str, Option<i64>, &str)> = plan
            .actions
            .iter()
            .filter(|action| action.status == "in_progress")
            .map(|action| (action.agent.as_str(), action.step, action.feature.as_str()))
            .collect();
        let identity = json!([
            plan.scope,
            plan.done,
            plan.total,
            stage,
            task.sight.as_ref().is_some_and(|s| s.working),
            task.labels.model,
            task.labels.effort,
            plan.active_subagents,
            active_lanes
        ]);
        let saved = &cache[&name];
        let result = if reuse && saved[0] == identity {
            saved[1].clone()
        } else {
            if !history::personal(Path::new(&source)) {
                task.sight = None;
            }
            let db = match &mut store {
                Some(db) => db,
                None => store.insert(Store::open(path, timeout)?),
            };
            estimate(db, &task)?
        };
        rows.push((index, result.clone()));
        next[name] = json!([identity, result]);
        plans[source] = result;
    }
    let result = json!({"tick":tick,"cache":next,"plans":plans,"rows":rows});
    eprintln!("result=<estimates>");
    Ok(result)
}
