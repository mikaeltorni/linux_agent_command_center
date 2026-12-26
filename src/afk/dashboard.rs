//! Reconcile publications and choose AFK cards from the resulting session rows.

use crate::{clock::parse_iso, pytext::strip, state::store};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::Path;

/// Recognize the tracker phase that accrues running time.
/// Parameters: row - one published session.
/// Returns: true while this session runs.
fn running(row: &Value) -> bool {
    eprintln!("row=<redacted>");
    let result = row["phase"]
        .as_str()
        .is_some_and(|phase| strip(phase).eq_ignore_ascii_case("running"));
    eprintln!("result={result}");
    result
}

/// Read the tracker and the matching taskbar publication.
/// Parameters: state - tracker directory.
/// Returns: status with current running agents, and the original taskbar data.
pub fn sources(state: &Path) -> (Value, Value) {
    eprintln!("state={state:?}");
    let mut status =
        Value::Object(store::read(&state.join("agent_status_snapshot.json")).unwrap_or_default());
    let bar = Value::Object(store::read(&state.join("model_status_bar.json")).unwrap_or_default());
    let observed = bar["lifecycle_observed_at"]
        .as_str()
        .filter(|stamp| !stamp.is_empty())
        .or_else(|| bar["updated_at"].as_str())
        .and_then(parse_iso);
    let published = status["updated_at"].as_str().and_then(parse_iso);
    let mut rows: Vec<_> = status["entries"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|row| row.is_object())
        .cloned()
        .collect();
    if observed.is_some() && observed >= published {
        merge_active(&mut rows, &bar, observed == published);
    }
    if !rows.is_empty() {
        status["entries"] = Value::Array(rows);
    }
    eprintln!("result=<redacted publications>");
    (status, bar)
}

/// Reconcile an earlier tracker tick with agents already active on the taskbar.
/// Parameters: rows - tracker entries; bar - taskbar document; simultaneous - publications have equal timestamps.
/// Returns: None.
fn merge_active(rows: &mut Vec<Value>, bar: &Value, simultaneous: bool) {
    eprintln!("rows=<redacted> bar=<redacted> simultaneous={simultaneous}");
    let mut positions: HashMap<_, _> = rows
        .iter()
        .enumerate()
        .filter_map(|(i, row)| Some((row["tmux_name"].as_str()?.to_owned(), i)))
        .collect();
    let agents = bar["providers"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|provider| provider["agents"].as_array())
        .flatten();
    for agent in agents.filter(|agent| running(agent)) {
        let Some(name) = agent["tmux_name"].as_str().filter(|name| !name.is_empty()) else {
            continue;
        };
        if let Some(&index) = positions.get(name) {
            let previous = &mut rows[index];
            if simultaneous && previous["phase"] != "DONE" {
                continue;
            }
            if let (Some(row), Some(fields)) = (previous.as_object_mut(), agent.as_object()) {
                row.extend(fields.clone());
            }
        } else {
            positions.insert(name.to_owned(), rows.len());
            rows.push(agent.clone());
        }
    }
    eprintln!("None");
}

/// Compute the remaining wait for a scheduled session.
/// Parameters: row - published session; now - frame time in Unix microseconds.
/// Returns: positive seconds rounded up, or None without a future deadline.
fn countdown(row: &Value, now: i64) -> Option<i64> {
    eprintln!("row=<redacted> now={now}");
    let result = row["queued_reset_at"]
        .as_str()
        .and_then(parse_iso)
        .and_then(|deadline| deadline.checked_sub(now))
        .filter(|delay| *delay > 0)
        .map(|delay| 1 + (delay - 1) / 1_000_000);
    eprintln!("result={result:?}");
    result
}

/// Assign a visible card to the question, running or waiting section.
/// Parameters: row - published session; wait - countdown for automatic resumption.
/// Returns: section position or None for a hidden session.
fn section(row: &Value, wait: Option<i64>) -> Option<usize> {
    eprintln!("row=<redacted> wait={wait:?}");
    let result = if row["phase"] == "ATTN" && row["phase_reason"] == "awaiting-user-answer" {
        Some(0)
    } else if wait.is_some() || row["model_at_capacity"] == true {
        Some(2)
    } else if running(row) {
        Some(1)
    } else {
        None
    };
    eprintln!("result={result:?}");
    result
}

/// Choose visible rows without returning copies of session contents.
/// Parameters: rows - publisher entries; now - frame time in Unix microseconds.
/// Returns: original indices and optional countdowns in publication order.
pub fn entries(rows: &[Value], now: i64) -> Vec<(usize, Option<i64>)> {
    eprintln!("rows=<redacted> now={now}");
    let result = rows
        .iter()
        .enumerate()
        .filter_map(|(index, row)| {
            let wait = countdown(row, now);
            section(row, wait).map(|_| (index, wait))
        })
        .collect();
    eprintln!("result={result:?}");
    result
}

/// Order selected sessions by section and workspace, leaving unassigned cards last.
/// Parameters: rows - visible session rows and their countdowns.
/// Returns: nonempty headings with workspace numbers and original indices.
pub fn sections(rows: &[(Value, Option<i64>)]) -> Value {
    eprintln!("rows=<redacted>");
    let mut groups = [Vec::new(), Vec::new(), Vec::new()];
    for (index, (row, wait)) in rows.iter().enumerate() {
        let workspace = row["workspace"].as_u64().unwrap_or_default();
        let group = section(row, *wait).unwrap_or(1);
        groups[group].push((workspace, index));
    }
    let heading = if groups[0].is_empty() {
        ""
    } else {
        "RUNNING AGENTS"
    };
    let result = Value::Array(
        ["AWAITING ANSWERS", heading, ""]
            .into_iter()
            .zip(groups)
            .filter(|(_, group)| !group.is_empty())
            .map(|(label, mut group)| {
                group.sort_by_key(|&(workspace, _)| (workspace == 0, workspace));
                json!([label, group])
            })
            .collect(),
    );
    eprintln!("result={result}");
    result
}
