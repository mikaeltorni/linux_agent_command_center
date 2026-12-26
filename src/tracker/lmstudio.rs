//! LM Studio process snapshots and console status.
use super::{commands::shown, now, Object, Tracker};
use crate::{
    process::output_within,
    state::{find_program, home_dir},
};
use serde_json::{json, Value};
use std::{io, process::Command, time::Duration};

/// Read the optional local process list without blocking a tracker tick indefinitely.
/// Parameters: none.
/// Returns: models, or None when LM Studio is missing or unavailable.
fn processes() -> Option<Vec<Value>> {
    eprintln!("parameters=none");
    let lms = find_program("lms").unwrap_or_else(|| home_dir().join(".lmstudio/bin/lms"));
    let result = output_within(
        Command::new(lms).args(["ps", "--json"]),
        Duration::from_secs(2),
    )
    .ok()
    .and_then(|bytes| serde_json::from_slice(&bytes).ok());
    eprintln!("result=<redacted process list>");
    result
}

/// Update process fields without replacing prediction counters.
/// Parameters: models - last known model table.
/// Returns: refreshed table, unchanged if the query failed.
pub fn refresh(mut models: Value) -> Value {
    eprintln!("models=<redacted>");
    if let Some(rows) = processes() {
        if models.is_null() {
            models = json!({});
        }
        if let Some(table) = models.as_object_mut() {
            for row in rows {
                let key = ["identifier", "modelKey", "path"]
                    .into_iter()
                    .find_map(|field| row[field].as_str().filter(|id| !id.is_empty()));
                let Some(key) = key else { continue };
                let Some(stats) = table
                    .entry(key)
                    .or_insert_with(|| json!({}))
                    .as_object_mut()
                else {
                    continue;
                };
                stats.insert("updated_at".into(), now().into());
                for field in [
                    "status",
                    "queued",
                    "parallel",
                    "contextLength",
                    "maxContextLength",
                    "displayName",
                ] {
                    stats.insert(field.into(), row[field].clone());
                }
            }
        }
    }
    eprintln!("result=<redacted model table>");
    models
}

/// Group a prediction count by thousands.
/// Parameters: value - model input or output count.
/// Returns: grouped count or a question mark for invalid counters.
pub(super) fn count(value: &Value) -> String {
    eprintln!("value=<redacted counter>");
    let numeric = value
        .as_str()
        .and_then(|s| s.trim().parse::<i128>().ok())
        .or_else(|| value.as_i64().map(i128::from))
        .or_else(|| value.as_f64().map(|n| n as i128));
    let result = numeric
        .map(|n| {
            let mut text = n.unsigned_abs().to_string();
            for pos in (1..text.len()).rev().skip(2).step_by(3) {
                text.insert(pos, ',');
            }
            if n < 0 {
                text.insert(0, '-');
            }
            text
        })
        .unwrap_or_else(|| "?".into());
    eprintln!("result={result}");
    result
}

/// Compose a monitor line from a prediction and its current process status.
/// Parameters: stats - counters for one model.
/// Returns: compact throughput, counts, status and queue depth.
pub fn summary(stats: &Value) -> String {
    eprintln!("stats=<redacted>");
    let mut parts = vec![throughput(&stats["tokensPerSecond"])];
    if stats.as_object().is_none_or(Object::is_empty) {
        parts[0] = "LM TPS n/a".into();
    }
    for (field, prefix) in [("predictedTokensCount", "out"), ("promptTokensCount", "in")] {
        if !stats[field].is_null() {
            parts.push(format!("{prefix} {}", count(&stats[field])));
        }
    }
    if let Some(status) = stats["status"].as_str().filter(|s| !s.is_empty()) {
        parts.push(status.into());
    }
    let queue = &stats["queued"];
    if !queue.is_null() && queue.as_f64() != Some(0.0) && queue != false {
        parts.push(format!("q {}", shown(queue)));
    }
    let result = parts.join(", ");
    eprintln!("result=<redacted model status>");
    result
}

/// Refresh and print all known models in identifier order.
/// Parameters: tracker - locked table provider.
/// Returns: zero or a table access error.
pub fn show(tracker: &Tracker) -> io::Result<u8> {
    eprintln!("tracker=<redacted>");
    let mut lines = Vec::new();
    tracker.update(|state| {
        let old = state.get("lmstudio").unwrap_or(&Value::Null);
        let models = refresh(old.clone());
        if let Some(table) = models.as_object() {
            let mut rows: Vec<_> = table.iter().collect();
            rows.sort_by_key(|(id, _)| *id);
            lines.extend(
                rows.into_iter()
                    .map(|(id, stats)| format!("{id}: {}", summary(stats))),
            );
        }
        if &models == old {
            return false;
        }
        state.insert("lmstudio".into(), models);
        true
    })?;
    if lines.is_empty() {
        lines.push("No LM Studio stats observed yet.".into());
    }
    println!("{}", lines.join("\n"));
    eprintln!("result=0");
    Ok(0)
}

/// Convert a numeric or text metric.
/// Parameters: value - model or usage counter.
/// Returns: number when available.
pub(super) fn numeric(value: &Value) -> Option<f64> {
    eprintln!("value=<redacted metric>");
    let result = value
        .as_f64()
        .or_else(|| value.as_str()?.trim().parse().ok());
    eprintln!("result={result:?}");
    result
}

/// Format one prediction speed.
/// Parameters: value - tokens per second.
/// Returns: speed with units or an unavailable marker.
pub(super) fn throughput(value: &Value) -> String {
    eprintln!("value=<redacted metric>");
    let result = numeric(value)
        .map(|n| format!("{n:.1} tok/s"))
        .unwrap_or_else(|| "n/a".into());
    eprintln!("result={result}");
    result
}
