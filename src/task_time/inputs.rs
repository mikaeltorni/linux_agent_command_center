//! Pure estimation inputs and read-only views. These calls never open the calibration database.
use crate::{
    clock,
    pytext::strip,
    workflow,
    worktree::{extract, records},
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Plan(workflow::timing::Outline),
    Seconds {
        intervals: Vec<(i64, i64)>,
        cutoff: i64,
    },
    Contexts {
        files: Vec<PathBuf>,
        started: i64,
        cutoff: i64,
    },
    Published {
        snapshot: PathBuf,
        source: PathBuf,
    },
}

/// Merge and clip intervals in integer microseconds relative to request start.
/// Parameters: intervals - native spans; cutoff - final plan edit relative to request.
/// Returns: non-overlapping active seconds.
pub(super) fn seconds(mut intervals: Vec<(i64, i64)>, cutoff: i64) -> f64 {
    eprintln!("intervals={intervals:?} cutoff={cutoff}");
    intervals.sort_unstable();
    let mut cursor = 0;
    let mut result = 0.0;
    for (start, end) in intervals {
        let start = start.max(cursor);
        let end = end.min(cutoff);
        if end > start {
            result += (end - start) as f64 / 1e6;
            cursor = end;
        }
    }
    eprintln!("{result}");
    result
}

/// Extract the native selectors only for turn contexts inside the measured window.
/// Parameters: record - one private transcript record; started - first UTC microsecond; cutoff - last UTC microsecond.
/// Returns: the normalized model and effort if available.
fn context(record: &Value, started: i64, cutoff: i64) -> Option<(String, String)> {
    eprintln!("record=<private> started={started} cutoff={cutoff}");
    let result = (|| {
        let at = clock::parse_iso(record["timestamp"].as_str()?)?;
        if !(started..=cutoff).contains(&at) {
            return None;
        }
        let payload = &record["payload"];
        Some((
            strip(payload["model"].as_str()?).to_owned(),
            strip(payload["effort"].as_str()?).to_lowercase(),
        ))
    })();
    eprintln!("result={result:?}");
    result
}

/// Collect distinct selectors while keeping private transcript bodies out of the bridge.
/// Parameters: files - selected transcript paths; started - first UTC microsecond; cutoff - last UTC microsecond.
/// Returns: null for mixed selectors, an empty array for missing evidence or the single pair.
fn contexts(files: &[PathBuf], started: i64, cutoff: i64) -> Value {
    eprintln!("files=<private> started={started} cutoff={cutoff}");
    let sets = crate::runtime_history::collect_observations(files, |path| {
        let mut pairs = BTreeSet::new();
        if let Err(error) = records::each_line(path, false, |line| {
            if let Some(pair) = extract::parse(line)
                .filter(|row| row["type"] == "turn_context")
                .and_then(|row| context(&row, started, cutoff))
            {
                pairs.insert(pair);
            }
        }) {
            eprintln!("transcript={path:?} error={error}");
        }
        Some(pairs)
    });
    let pairs: BTreeSet<_> = sets.into_iter().flatten().collect();
    let result = match pairs.len() {
        0 => json!([]),
        1 => json!(pairs.first()),
        _ => Value::Null,
    };
    eprintln!("result={result}");
    result
}

/// Read only the published estimate matching a single source.
/// Parameters: snapshot - tracker snapshot path; source - project directory or plan.
/// Returns: matching estimate or an empty object.
fn published(snapshot: &Path, source: &Path) -> Value {
    eprintln!("snapshot={snapshot:?} source={source:?}");
    let path = workflow::plan_path(source);
    let result = std::fs::read(snapshot)
        .ok()
        .and_then(|raw| serde_json::from_slice::<Value>(&raw).ok())
        .and_then(|mut data| {
            data.get_mut("workflow_estimates")?
                .as_object_mut()?
                .remove(path.to_str()?)
        })
        .filter(Value::is_object)
        .unwrap_or_else(|| json!({}));
    eprintln!("result=<estimate>");
    result
}

/// Dispatch non-mutating input preparation independently of history storage.
/// Parameters: query - typed plan, timing or snapshot request.
/// Returns: matching bridge result.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<timing inputs>");
    let result = match query {
        Query::Plan(outline) => workflow::timing::facts(outline),
        Query::Seconds { intervals, cutoff } => json!(seconds(intervals, cutoff)),
        Query::Contexts {
            files,
            started,
            cutoff,
        } => contexts(&files, started, cutoff),
        Query::Published { snapshot, source } => published(&snapshot, &source),
    };
    eprintln!("result=<timing reply>");
    result
}
