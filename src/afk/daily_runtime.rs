//! Normalize daily measurements and calibrate historical estimates from recorded days.
use crate::{clock, task_time::median};
use serde::Deserialize;
use serde_json::{json, Map, Number, Value};
use std::collections::{BTreeMap, BTreeSet};

mod grid;
mod ledger;
type Object = Map<String, Value>;
type Durations = BTreeMap<String, f64>;
type Daily = BTreeMap<String, Durations>;
pub(super) type Tokens = BTreeMap<String, u64>;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Grid {
        daily: Value,
        today: String,
        time_tint: [i64; 3],
        token_tint: [i64; 3],
    },
    Slices {
        start: Number,
        end: Number,
    },
    Windows {
        raw: Vec<Value>,
    },
    Fill {
        days: Value,
        coverage: Value,
        spans: Value,
        now: Number,
    },
    Observe {
        sample: Value,
    },
    Cell {
        seconds: Number,
        estimated: bool,
    },
    Days {
        raw: Value,
    },
    Models {
        raw: Value,
    },
    Tokens {
        raw: Value,
    },
    Cells {
        measured: Value,
        tokens: Value,
        harnesses: Value,
        today: String,
    },
}

/// Accept only positive finite measurements within the ledger's duration limit.
/// Parameters: value - untrusted duration from disk.
/// Returns: valid seconds, excluding booleans and non-numeric fields.
fn duration(value: &Value) -> Option<f64> {
    eprintln!("value=<measurement>");
    let result = value.as_f64().filter(|n| *n > 0.0 && *n <= 1e12);
    eprintln!("result={result:?}");
    result
}

/// Select nonempty names and normalize model and effort labels.
/// Parameters: raw - daily model entries.
/// Returns: retained models with normalized metadata.
fn models(raw: &Value) -> Object {
    eprintln!("raw=<models>");
    let mut result = Object::new();
    for (name, row) in raw.as_object().into_iter().flatten() {
        let name = name.trim();
        if name.is_empty() {
            continue;
        }
        let Some(seconds) = duration(&row["seconds"]) else {
            continue;
        };
        let kind = row["kind"]
            .as_str()
            .unwrap_or_default()
            .trim()
            .to_lowercase();
        let efforts: Object = row["efforts"]
            .as_object()
            .into_iter()
            .flatten()
            .filter_map(|(label, n)| {
                let label = label.trim();
                if label.is_empty() {
                    return None;
                }
                Some((label.to_lowercase(), json!(duration(n)?)))
            })
            .collect();
        result.insert(
            name.into(),
            json!({"seconds":seconds,"kind":kind,"efforts":efforts}),
        );
    }
    eprintln!("result=<models>");
    result
}

/// Read only canonical calendar dates supported by the Python ledger.
/// Parameters: raw - a map of day strings to observations.
/// Returns: valid dates and their original values.
fn dates(raw: &Value) -> impl Iterator<Item = (&String, &Value)> {
    eprintln!("raw=<calendar>");
    let result = raw
        .as_object()
        .into_iter()
        .flatten()
        .filter(|(day, _)| !day.starts_with("0000") && clock::days(day).is_some());
    eprintln!("result=<date iterator>");
    result
}

/// Keep nonempty measurements for each valid local date.
/// Parameters: raw - ledger fragment, by_model - select the per-model shape.
/// Returns: normalized daily measurements.
fn days(raw: &Value, by_model: bool) -> Object {
    eprintln!("raw=<ledger> by_model={by_model}");
    let result = dates(raw)
        .filter_map(|(day, row)| {
            let valid = if by_model {
                models(row)
            } else {
                row.as_object()?
                    .iter()
                    .filter(|(_, n)| duration(n).is_some())
                    .map(|(k, n)| (k.clone(), n.clone()))
                    .collect()
            };
            (!valid.is_empty()).then(|| (day.clone(), Value::Object(valid)))
        })
        .collect();
    eprintln!("result=<daily measurements>");
    result
}

/// Validate processed-token counts without accepting floating-point totals.
/// Parameters: raw - token counts keyed by local date.
/// Returns: positive integer observations in chronological order.
pub(super) fn counts(raw: &Value) -> Tokens {
    eprintln!("raw=<counts>");
    let result = dates(raw)
        .filter_map(|(day, n)| {
            n.as_u64()
                .filter(|n| (1..=1_000_000_000_000_000_000).contains(n))
                .map(|n| (day.clone(), n))
        })
        .collect();
    eprintln!("result=<counts>");
    result
}

/// Estimate throughput from the most recent 28 completed days with a minute of evidence.
/// Parameters: tokens - processed counts, seconds - matched runtime, today - current date.
/// Returns: median tokens per second or no calibration.
fn rate(tokens: &Tokens, seconds: &Durations, today: &str) -> Option<f64> {
    eprintln!("tokens=<counts> seconds=<measurements> today={today}");
    let rates: Vec<_> = seconds
        .iter()
        .rev()
        .filter(|(day, n)| day.as_str() < today && **n >= 60.0)
        .filter_map(|(day, n)| Some(*tokens.get(day)? as f64 / n))
        .take(28)
        .collect();
    let result = (!rates.is_empty()).then(|| median(&rates));
    eprintln!("result={result:?}");
    result
}

/// Render duration and activity intensity, keeping estimates gray.
/// Parameters: seconds - positive agent time, estimated - includes inferred activity.
/// Returns: rounded duration, display label, color and estimate flag.
fn cell(seconds: f64, estimated: bool) -> Value {
    eprintln!("seconds={seconds} estimated={estimated}");
    let rounded = seconds.round_ties_even().max(1.0) as u64;
    let label = match rounded {
        0..=59 => format!("{rounded}s"),
        60..=3599 => format!("{}:{:02}", rounded / 60, rounded % 60),
        _ => format!("{}h{:02}m", rounded / 3600, rounded / 60 % 60),
    };
    let fraction = (seconds / 28800.0).min(1.0);
    let channel = |a: f64, b: f64| (a + (b - a) * fraction).round_ties_even() as u8;
    let (label, color) = if estimated {
        (format!("~{label}"), "#b1b6bc".to_owned())
    } else {
        (
            label,
            format!(
                "#{:02x}{:02x}{:02x}",
                channel(255., 120.),
                channel(190., 255.),
                channel(133., 103.)
            ),
        )
    };
    let result = json!({"seconds":rounded,"label":label,"color":color,"estimated":estimated});
    eprintln!("result={result}");
    result
}

/// Pair counts and measurements only when the same harness has both.
/// Parameters: measured - recorded day durations, tokens - workspace usage,
/// harnesses - processed usage by harness, today - current local date.
/// Returns: missing harness durations and unassigned workspace estimates.
fn estimates(
    measured: &Daily,
    tokens: &Tokens,
    harnesses: &BTreeMap<String, Tokens>,
    today: &str,
) -> (Daily, Durations) {
    eprintln!("measured=<days> tokens=<counts> harnesses=<counts> today={today}");
    let totals = measured
        .iter()
        .map(|(day, row)| (day.clone(), row.values().sum()))
        .collect();
    let mut recorded = BTreeMap::<String, u128>::new();
    let mut paired = Tokens::new();
    let mut matched = Durations::new();
    for (kind, usage) in harnesses {
        for (day, n) in usage {
            *recorded.entry(day.clone()).or_default() += u128::from(*n);
            if let Some(seconds) = measured.get(day).and_then(|row| row.get(kind)) {
                let total = paired.entry(day.clone()).or_default();
                *total = total.saturating_add(*n);
                *matched.entry(day.clone()).or_default() += seconds;
            }
        }
    }
    let workspace = rate(&paired, &matched, today)
        .or_else(|| rate(tokens, &totals, today))
        .unwrap_or(2000.0);
    let mut inferred = Daily::new();
    for (kind, usage) in harnesses {
        let history = measured
            .iter()
            .filter_map(|(day, row)| Some((day.clone(), *row.get(kind)?)))
            .collect();
        let speed = rate(usage, &history, today).unwrap_or(workspace);
        for (day, n) in usage {
            if day.as_str() < today && !history.contains_key(day) {
                inferred
                    .entry(day.clone())
                    .or_default()
                    .insert(kind.clone(), *n as f64 / speed);
            }
        }
    }
    let extra = tokens
        .iter()
        .filter_map(|(day, n)| {
            let rest = u128::from(*n).saturating_sub(*recorded.get(day).unwrap_or(&0));
            (day.as_str() < today && !totals.contains_key(day) && rest > 0)
                .then(|| (day.clone(), rest as f64 / workspace))
        })
        .collect();
    eprintln!("result=<estimates>");
    (inferred, extra)
}

/// Combine measured and estimated activity without counting recorded sessions twice.
/// Parameters: measured - day and harness durations, tokens - workspace usage,
/// harnesses - per-harness token maps, today - current local date.
/// Returns: total cells and per-harness cells by day.
fn cells(measured: &Daily, tokens: &Value, harnesses: &Value, today: &str) -> Value {
    eprintln!("measured=<days> tokens=<counts> harnesses=<counts> today={today}");
    let usage = harnesses
        .as_object()
        .into_iter()
        .flatten()
        .map(|(kind, row)| (kind.clone(), counts(row)))
        .collect();
    let (inferred, extra) = estimates(measured, &counts(tokens), &usage, today);
    let mut totals = Object::new();
    let mut details = Object::new();
    let empty = Durations::new();
    for day in measured
        .keys()
        .chain(inferred.keys())
        .chain(extra.keys())
        .collect::<BTreeSet<_>>()
    {
        let actual = measured.get(day).unwrap_or(&empty);
        let guesses = inferred.get(day).unwrap_or(&empty);
        let seconds = actual.values().sum::<f64>()
            + (guesses.values().sum::<f64>() + extra.get(day).unwrap_or(&0.0));
        totals.insert(
            day.clone(),
            cell(seconds, !guesses.is_empty() || extra.contains_key(day)),
        );
        let row: Object = actual
            .iter()
            .chain(guesses)
            .map(|(kind, n)| (kind.clone(), cell(*n, guesses.contains_key(kind))))
            .collect();
        if !row.is_empty() {
            details.insert(day.clone(), Value::Object(row));
        }
    }
    eprintln!("result=<calendar>");
    json!([totals, details])
}

/// Dispatch a typed activity request.
/// Parameters: operation - calendar query and projected observations.
/// Returns: native activity response or malformed measurement error.
pub fn answer(operation: Operation) -> Result<Value, serde_json::Error> {
    eprintln!("operation=<calendar>");
    let result = match operation {
        Operation::Grid {
            daily,
            today,
            time_tint,
            token_tint,
        } => grid::build(daily, today, time_tint, token_tint),
        Operation::Slices { start, end } => json!(ledger::slices(
            serde_json::from_value(start.into())?,
            serde_json::from_value(end.into())?
        )),
        Operation::Windows { raw } => json!(ledger::windows(raw)),
        Operation::Fill {
            days,
            coverage,
            spans,
            now,
        } => json!(ledger::fill(
            serde_json::from_value(days)?,
            serde_json::from_value(coverage)?,
            serde_json::from_value(spans)?,
            serde_json::from_value(now.into())?
        )),
        Operation::Observe { sample } => ledger::observe(serde_json::from_value(sample)?),
        Operation::Cell { seconds, estimated } => {
            cell(seconds.as_f64().unwrap_or_default(), estimated)
        }
        Operation::Days { raw } => Value::Object(days(&raw, false)),
        Operation::Models { raw } => Value::Object(days(&raw, true)),
        Operation::Tokens { raw } => json!(counts(&raw)),
        Operation::Cells {
            measured,
            tokens,
            harnesses,
            today,
        } => cells(
            &serde_json::from_value(measured)?,
            &tokens,
            &harnesses,
            &today,
        ),
    };
    eprintln!("result=<activity>");
    Ok(result)
}
