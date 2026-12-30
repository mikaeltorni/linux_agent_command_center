//! Pure estimation inputs and read-only views. These calls never open the calibration database.
use crate::monitor_trace as eprintln;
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
    Source {
        project: PathBuf,
        assigned: Option<PathBuf>,
    },
    Sessions {
        registry: Vec<String>,
        entries: Vec<String>,
    },
    Live {
        launch: (String, String),
        reported: String,
        native: (String, String),
    },
    Labels {
        project: String,
        kind: String,
        model: String,
        effort: String,
    },
    Sample {
        key: String,
        #[serde(deserialize_with = "duration")]
        seconds: f64,
        units: i64,
    },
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

/// Decode duration text, including non-finite floats which JSON cannot carry as numbers.
/// Parameters: input - serialized duration field.
/// Returns: a numeric duration for domain validation or a decoding error.
fn duration<'de, D: serde::Deserializer<'de>>(input: D) -> Result<f64, D::Error> {
    eprintln!("input=<duration field>");
    let result = String::deserialize(input)?
        .parse::<f64>()
        .map_err(serde::de::Error::custom)?;
    eprintln!("{result}");
    Ok(result)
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
            std::eprintln!("transcript={path:?} error={error}");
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

/// Keep assigned plans ahead of the legacy local fallback for absolute projects.
/// Parameters: project - registered directory; assigned - verified private workflow.
/// Returns: a plan path or null for a relative project.
fn source(project: PathBuf, assigned: Option<PathBuf>) -> Value {
    eprintln!("project=<private> assigned=<private>");
    let result = project
        .is_absolute()
        .then(|| assigned.unwrap_or_else(|| project.join("tmp/workflow.md")));
    eprintln!("result=<workflow path>");
    json!(result)
}

/// Join published statuses to the newest registry row for each exact tmux name.
/// Parameters: registry - names in registration order; entries - names in publication order.
/// Returns: status and registry index pairs for matched sessions.
fn sessions(registry: Vec<String>, entries: Vec<String>) -> Value {
    eprintln!("registry=<private> entries=<private>");
    let by_name: std::collections::HashMap<_, _> = registry
        .into_iter()
        .enumerate()
        .map(|(index, name)| (name, index))
        .collect();
    let result = entries
        .iter()
        .enumerate()
        .filter_map(|(index, name)| by_name.get(name).map(|row| json!([index, row])))
        .collect();
    eprintln!("result={result}");
    result
}

/// Normalize the effort label used by calibration and live observation.
/// Parameters: effort - selected tier.
/// Returns: trimmed lower-case tier.
fn tier(effort: &str) -> String {
    eprintln!("effort=<selector>");
    let result = strip(effort).to_lowercase();
    eprintln!("result=<selector>");
    result
}

/// Resolve current provider evidence over published and launch selectors.
/// Parameters: launch - launch selectors; reported - publisher effort; native - provider overrides.
/// Returns: model and reasoning tier.
fn live(launch: (String, String), reported: String, native: (String, String)) -> Value {
    eprintln!("launch=<selectors> reported=<selector> native=<selectors>");
    let model = if native.0.is_empty() {
        launch.0
    } else {
        native.0
    };
    let effort = if native.1.is_empty() {
        tier(if reported.is_empty() {
            &launch.1
        } else {
            &reported
        })
    } else {
        native.1
    };
    let result = json!([model, effort]);
    eprintln!("result=<selectors>");
    result
}

/// Validate a completed sample before opening or modifying the database.
/// Parameters: key - private identity; seconds - elapsed time; units - action count.
/// Returns: whether the sample can train the estimator.
pub(super) fn valid_sample(key: &str, seconds: f64, units: i64) -> bool {
    eprintln!("key=<private> seconds={seconds} units={units}");
    let result = !strip(key).is_empty() && seconds.is_finite() && seconds > 0. && units > 0;
    eprintln!("{result}");
    result
}

/// Dispatch non-mutating input preparation independently of history storage.
/// Parameters: query - typed plan, timing or snapshot request.
/// Returns: matching bridge result.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<timing inputs>");
    let result = match query {
        Query::Source { project, assigned } => source(project, assigned),
        Query::Sessions { registry, entries } => sessions(registry, entries),
        Query::Live {
            launch,
            reported,
            native,
        } => live(launch, reported, native),
        Query::Labels {
            project,
            kind,
            model,
            effort,
        } => json!({
            "project":project,"kind":kind,"model":model,"effort":tier(&effort)
        }),
        Query::Sample {
            key,
            seconds,
            units,
        } => json!(valid_sample(&key, seconds, units)),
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
