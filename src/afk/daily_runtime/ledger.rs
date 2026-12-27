//! Merge monitor samples with retained working periods on the local calendar.
use super::{clock, Daily};
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

type Range = (f64, f64);
type Models = BTreeMap<(String, String, String), i64>;
type Counts = BTreeMap<String, i64>;

/// Split an interval at local midnights, including offset transitions.
/// Parameters: start - inclusive epoch seconds; end - exclusive epoch seconds.
/// Returns: dates and elapsed seconds.
pub(super) fn slices(mut start: f64, end: f64) -> Vec<(String, f64)> {
    eprintln!("start={start} end={end}");
    let mut result = Vec::new();
    while start < end {
        let day = clock::local_date(start);
        let Some(index) = clock::days(&day) else {
            break;
        };
        let stop = end.min(clock::from_local(((index + 1) * 86400) as f64));
        if stop <= start {
            break;
        }
        result.push((day, stop - start));
        start = stop;
    }
    eprintln!("result={result:?}");
    result
}

/// Accept a complete, increasing pair of ledger timestamps.
/// Parameters: row - untrusted persisted interval.
/// Returns: validated endpoints or no interval.
fn window(row: &Value) -> Option<Range> {
    eprintln!("row=<observation>");
    let result = row
        .as_array()
        .filter(|v| v.len() == 2)
        .and_then(|v| v[0].as_f64().zip(v[1].as_f64()))
        .filter(|&(a, b)| 0. < a && a < b && b < 32_503_680_000.);
    eprintln!("result={result:?}");
    result
}

/// Normalize overlapping and adjacent coverage recorded across restarts.
/// Parameters: raw - untrusted coverage rows.
/// Returns: ordered disjoint windows.
pub(super) fn windows(raw: Vec<Value>) -> Vec<Range> {
    eprintln!("raw=<coverage>");
    let mut rows: Vec<_> = raw.iter().filter_map(window).collect();
    rows.sort_by(|a, b| a.0.total_cmp(&b.0));
    let mut result: Vec<Range> = Vec::new();
    for (start, end) in rows {
        if let Some(last) = result.last_mut().filter(|last| last.1 >= start) {
            last.1 = last.1.max(end);
        } else {
            result.push((start, end));
        }
    }
    eprintln!("result={result:?}");
    result
}

/// Add only the portions of historical turns outside sampled coverage.
/// Parameters: days - measured seconds; coverage - normalized windows; spans - harness periods; now - observation deadline.
/// Returns: combined daily measurements.
pub(super) fn fill(
    mut days: Daily,
    coverage: Vec<Range>,
    spans: Vec<(String, f64, f64)>,
    now: f64,
) -> Daily {
    eprintln!("days=<runtime> coverage=<windows> spans=<history> now={now}");
    for (kind, mut cursor, stop) in spans {
        let end = stop.min(now);
        let mut index = coverage.partition_point(|&(_, right)| right <= cursor);
        while cursor < end {
            let (left, right) = coverage.get(index).copied().unwrap_or((end, end));
            for (day, seconds) in slices(cursor, end.min(left)) {
                *days
                    .entry(day)
                    .or_default()
                    .entry(kind.clone())
                    .or_default() += seconds;
            }
            cursor = right;
            index += 1;
        }
    }
    eprintln!("result=<measurements>");
    days
}

#[derive(Deserialize)]
pub struct Sample {
    at: f64,
    previous: Option<f64>,
    saved: Option<f64>,
    dirty: bool,
    gap: f64,
    checkpoint: f64,
    tail: Option<Range>,
    counts: Counts,
    next: Counts,
    models: Vec<((String, String, String), i64)>,
    incoming: Vec<((String, String, String), i64)>,
    daily: Daily,
    details: Value,
}

/// Accumulate one slice of per-model active time and effort.
/// Parameters: details - model calendar; day - local date; models - prior active counts; seconds - elapsed time.
/// Returns: None.
fn add_models(details: &mut Value, day: &str, models: &Models, seconds: f64) {
    eprintln!("details=<models> day={day} models=<counts> seconds={seconds}");
    for ((name, kind, effort), count) in models {
        if name.is_empty() || *count <= 0 {
            continue;
        }
        let entry = &mut details[day][name];
        if entry.is_null() {
            *entry = json!({"kind":kind,"seconds":0.0,"efforts":{}});
        }
        let delta = seconds * (*count as f64);
        entry["seconds"] = json!(entry["seconds"].as_f64().unwrap_or_default() + delta);
        if entry["kind"].as_str().unwrap_or_default().is_empty() {
            entry["kind"] = json!(kind);
        }
        if !effort.is_empty() {
            let amount = &mut entry["efforts"][effort];
            *amount = json!(amount.as_f64().unwrap_or_default() + delta);
        }
    }
    eprintln!("None");
}

/// Detect an active count decrease for either dimension.
/// Parameters: before - prior observations; after - current observations.
/// Returns: whether a checkpoint is needed on stop.
fn decreased<K: Ord>(before: &BTreeMap<K, i64>, after: &BTreeMap<K, i64>) -> bool {
    eprintln!("before=<counts> after=<counts>");
    let result = before
        .iter()
        .any(|(key, count)| after.get(key).unwrap_or(&0) < count);
    eprintln!("result={result}");
    result
}

/// Apply a monotonic sample without bridging monitor downtime.
/// Parameters: sample - current counters, prior counters and affected calendar days.
/// Returns: changed dates, coverage tail and checkpoint decision.
pub(super) fn observe(sample: Sample) -> Value {
    eprintln!("sample=<runtime>");
    let Sample {
        at,
        previous,
        saved,
        mut dirty,
        gap,
        checkpoint,
        tail,
        counts,
        next,
        models,
        incoming,
        mut daily,
        mut details,
    } = sample;
    let models: Models = models.into_iter().collect();
    let mut interval = None;
    let mut replace = false;
    if let Some(start) = previous.filter(|p| at > *p && at - *p <= gap) {
        interval = Some(match tail {
            Some((left, right)) if right >= start => {
                replace = true;
                (left, right.max(at))
            }
            _ => (start, at),
        });
        if !counts.is_empty() || !models.is_empty() {
            for (day, seconds) in slices(start, at) {
                let totals = daily.entry(day.clone()).or_default();
                for (kind, n) in &counts {
                    *totals.entry(kind.clone()).or_default() += seconds * (*n as f64);
                }
                add_models(&mut details, &day, &models, seconds);
            }
        }
        dirty = true;
    }
    let stopped = decreased(&counts, &next) || decreased(&models, &incoming.into_iter().collect());
    let save = dirty && (stopped || saved.is_none_or(|t| at - t >= checkpoint));
    let result = json!({"interval":interval,"replace":replace,"daily":daily,"details":details,"dirty":dirty,"save":save});
    eprintln!("result=<checkpoint>");
    result
}
