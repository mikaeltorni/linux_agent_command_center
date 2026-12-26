//! Sums up the last 24 hours of all agents in one line.

use crate::clock::{days, from_local, parse_iso};
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{Map, Value};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

const DAY: i64 = 86_400;
/// A rolling commit count older than this many seconds is recomputed from the days.
const COMMITS_FRESH: f64 = 360.0;
const EFFORTS: [&str; 8] = [
    "none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra",
];
const LONGEST_MODEL: usize = 48;
/// A model name with this many digits in a row is an identifier, not a name.
const IDENTIFIER_DIGITS: usize = 15;

/// Documents the line is made from.
#[derive(Debug, Deserialize)]
pub struct Request {
    /// Folder with the saved token and runtime days.
    state: PathBuf,
    status: Value,
    bar: Value,
    activity: Value,
    now: f64,
}

/// Write the line.
///
/// Parameters: request - state folder, documents and Unix time.
/// Returns: the line, or None when nothing is known.
pub fn line(request: &Request) -> Option<String> {
    eprintln!("request=<redacted>");
    let Request {
        state,
        status,
        bar,
        activity,
        now,
    } = request;
    let running = running(status, bar);
    let tokens = tokens(state, activity, *now);
    let runtime = runtime(state, activity, *now);
    let favorite = favorite(bar, *now);
    let recorded = activity
        .as_object()
        .is_some_and(|fields| !fields.is_empty());
    if !recorded && running.is_none() && tokens == 0 && runtime == 0.0 && favorite.is_none() {
        eprintln!("result=None");
        return None;
    }
    let model = match favorite {
        Some((name, Some(effort))) => format!("{name} ({effort})"),
        Some((name, None)) => name,
        None => "Unavailable".into(),
    };
    let result = Some(format!(
        "{} running | {} commits | {} tokens | {} total runtime | {model} as favourite model",
        running.unwrap_or(0),
        commits(activity, *now),
        compact(tokens),
        duration(runtime)
    ));
    eprintln!("result=<redacted>");
    result
}

/// Shorten a token count.
///
/// Parameters: count - tokens.
/// Returns: text such as `123K`, `5.5M` or `1.25B`.
pub fn compact(count: i64) -> String {
    eprintln!("count={count:?}");
    let trimmed = |text: String| text.trim_end_matches('0').trim_end_matches('.').to_owned();
    let size = count as f64;
    let result = match count {
        1_000_000_000.. => trimmed(format!("{:.2}", size / 1e9)) + "B",
        100_000_000.. => format!("{:.0}M", size / 1e6),
        1_000_000.. => trimmed(format!("{:.1}", size / 1e6)) + "M",
        1000.. => format!("{:.0}K", size / 1e3),
        _ => count.to_string(),
    };
    eprintln!("result={result:?}");
    result
}

/// Write a length of time.
///
/// Parameters: seconds - duration.
/// Returns: text such as `2h05m`, `5m` or `9s`.
fn duration(seconds: f64) -> String {
    eprintln!("seconds={seconds:?}");
    let total = seconds.round_ties_even() as i64;
    let result = match total {
        3600.. => format!("{}h{:02}m", total / 3600, total % 3600 / 60),
        60.. => format!("{}m", total / 60),
        _ => format!("{total}s"),
    };
    eprintln!("result={result:?}");
    result
}

/// Read a JSON file.
///
/// Parameters: path - file.
/// Returns: its value, null when it is missing or damaged.
fn read(path: &Path) -> Value {
    eprintln!("path={path:?}");
    let result = std::fs::read(path)
        .ok()
        .and_then(|text| serde_json::from_slice(&text).ok())
        .unwrap_or_default();
    eprintln!("result=<redacted>");
    result
}

/// Read a duration or remaining time.
///
/// Parameters: value - JSON value.
/// Returns: the number, or None for anything else and negative numbers.
fn seconds(value: &Value) -> Option<f64> {
    eprintln!("value=<redacted>");
    let result = value.as_f64().filter(|number| *number >= 0.0);
    eprintln!("result={result:?}");
    result
}

/// Measure how much of a local day lies in the last 24 hours.
///
/// Parameters: key - date such as `2026-12-25`; now - Unix time.
/// Returns: the share of the day's elapsed time, 0 for other text.
fn share(key: &str, now: f64) -> f64 {
    eprintln!("key=<redacted> now={now:?}");
    let Some(day) = days(key) else { return 0.0 };
    let start = from_local((day * DAY) as f64);
    let end = from_local(((day + 1) * DAY) as f64).min(now);
    if end <= start {
        eprintln!("result={:?}", 0.0);
        return 0.0;
    }
    let result = (end - start.max(now - DAY as f64)).max(0.0) / (end - start);
    eprintln!("result={result:?}");
    result
}

/// Sum the tokens of today and yesterday, counted in UTC days.
///
/// Parameters: daily - tokens by date; now - Unix time.
/// Returns: the total.
fn recent(daily: &Value, now: f64) -> i64 {
    eprintln!("daily=<redacted> now={now:?}");
    let today = (now.floor() as i64).div_euclid(DAY);
    let rows = daily.as_object().into_iter().flatten();
    let result = rows
        .filter(|(key, _)| days(key).is_some_and(|day| (today - 1..=today).contains(&day)))
        .filter_map(|(_, count)| count.as_i64().filter(|count| *count > 0))
        .sum();
    eprintln!("result={result:?}");
    result
}

/// Count the tokens of the last day.
///
/// Parameters: state - state folder; activity - daily activity; now - Unix time.
/// Returns: the total, from the activity when the token record has none.
fn tokens(state: &Path, activity: &Value, now: f64) -> i64 {
    eprintln!("state={state:?} activity=<redacted> now={now:?}");
    let result = match recent(&read(&state.join("daily_token_usage.json"))["daily"], now) {
        0 => recent(&activity["daily"]["tokens"], now),
        total => total,
    };
    eprintln!("result={result:?}");
    result
}

/// Add up how long agents worked in the last 24 hours.
///
/// Parameters: state - state folder; activity - daily activity; now - Unix time.
/// Returns: seconds; sampled times fill days the activity does not cover.
fn runtime(state: &Path, activity: &Value, now: f64) -> f64 {
    eprintln!("state={state:?} activity=<redacted> now={now:?}");
    let cells = &activity["daily"]["runtime"];
    let sampled = read(&state.join("daily_agent_runtime.json"));
    let measured = cells
        .as_object()
        .into_iter()
        .flatten()
        .filter_map(|(day, cell)| Some(seconds(&cell["seconds"])? * share(day, now)));
    let samples = sampled["daily"].as_object().into_iter().flatten();
    let filled = samples
        .filter(|(day, _)| seconds(&cells[day.as_str()]["seconds"]).is_none())
        .filter_map(|(day, kinds)| {
            let total: f64 = kinds.as_object()?.values().filter_map(seconds).sum();
            Some(total * share(day, now))
        });
    let result = measured.chain(filled).sum::<f64>().max(0.0);
    eprintln!("result={result:?}");
    result
}

/// Count the commits of the last 24 hours.
///
/// Parameters: activity - daily activity; now - Unix time.
/// Returns: the recent rolling count, otherwise an estimate from the days.
fn commits(activity: &Value, now: f64) -> i64 {
    eprintln!("activity=<redacted> now={now:?}");
    let updated = activity["updated_at"]
        .as_str()
        .and_then(parse_iso)
        .map(|micros| now - micros as f64 / 1e6);
    let rolling = activity["commits_24h"].as_i64().filter(|count| *count >= 0);
    if let Some(count) =
        rolling.filter(|_| updated.is_some_and(|age| (0.0..=COMMITS_FRESH).contains(&age)))
    {
        eprintln!("result={:?}", count);
        return count;
    }
    let rows = activity["daily"]["commits"]
        .as_object()
        .into_iter()
        .flatten();
    let total: f64 = rows
        .filter_map(|(day, count)| {
            Some(count.as_i64().filter(|count| *count >= 0)? as f64 * share(day, now))
        })
        .sum();
    let result = total.round_ties_even() as i64;
    eprintln!("result={result:?}");
    result
}

/// Tell whether an agent is at work.
///
/// Parameters: agent - published status of one agent.
/// Returns: true during a turn; a running phase alone needs a started plan or a forecast.
fn works(agent: &Map<String, Value>) -> bool {
    eprintln!("agent=<redacted>");
    let field = |name: &str| agent.get(name).unwrap_or(&Value::Null);
    let phase = field("phase").as_str();
    if phase.is_some_and(|phase| phase != "RUNNING") {
        eprintln!("result={:?}", false);
        return false;
    }
    let estimate = field("task_time_estimate");
    let forecast =
        estimate["status"] == "estimated" && seconds(&estimate["remaining_seconds"]).is_some();
    let started = field("workflow")["interaction"]["state"] == "active";
    let result = *field("run_active") == true
        || *field("active_turn") == true
        || (phase.is_some() && (started || forecast));
    eprintln!("result={result:?}");
    result
}

/// Count the agents at work.
///
/// Parameters: status - agent snapshot; bar - model status.
/// Returns: the number, or None when neither document tells.
fn running(status: &Value, bar: &Value) -> Option<i64> {
    eprintln!("status=<redacted> bar=<redacted>");
    let total = bar["total_running"].as_i64();
    let count = |agents: &mut dyn Iterator<Item = &Value>| {
        agents
            .filter_map(Value::as_object)
            .filter(|agent| works(agent))
            .count() as i64
    };
    let result = match (
        status["entries"].as_array(),
        status["by_note_id"].as_object(),
    ) {
        (Some(entries), notes) if notes.is_some() || total.is_some() => {
            Some(count(&mut entries.iter()))
        }
        (None, Some(notes)) => Some(count(&mut notes.values())),
        _ => total.filter(|total| *total >= 0),
    };
    eprintln!("result={result:?}");
    result
}

/// Read the model of an agent.
///
/// Parameters: agent - row of the model status.
/// Returns: its name, or None when it is missing or not fit to show.
fn model(agent: &Value) -> Option<&str> {
    eprintln!("agent=<redacted>");
    let name = strip(agent["model"].as_str().unwrap_or_default());
    let kind = agent["kind"].as_str().unwrap_or_default();
    let plain = name
        .chars()
        .all(|letter| letter.is_alphanumeric() || " ._+-".contains(letter));
    let identifier = name
        .split(|letter: char| !letter.is_ascii_digit())
        .any(|digits| digits.len() >= IDENTIFIER_DIGITS);
    let shown = !name.is_empty() && name.len() <= LONGEST_MODEL && plain && !identifier;
    let result = (shown && name.to_lowercase() != kind.to_lowercase()).then_some(name);
    eprintln!("result=<redacted>");
    result
}

/// Find the model most agents used in the last 24 hours.
///
/// Parameters: bar - model status; now - Unix time.
/// Returns: its name and most used effort; equal counts go to the last name in order.
fn favorite(bar: &Value, now: f64) -> Option<(String, Option<String>)> {
    eprintln!("bar=<redacted> now={now:?}");
    let now = now.floor() as i64;
    let mut models: BTreeMap<&str, (usize, BTreeMap<&str, usize>)> = BTreeMap::new();
    let providers = bar["providers"].as_array().into_iter().flatten();
    for agent in providers
        .filter_map(|provider| provider["agents"].as_array())
        .flatten()
    {
        let Some(name) = model(agent) else { continue };
        let times = ["last_activity_at", "last_worked_at", "run_started_at"].iter();
        let last = times
            .filter_map(|key| parse_iso(agent[*key].as_str()?))
            .max()
            .map(|micros| micros.div_euclid(1_000_000));
        if !last.is_some_and(|last| (now - DAY..=now).contains(&last)) {
            continue;
        }
        let entry = models.entry(name).or_default();
        entry.0 += 1;
        if let Some(effort) = agent["reasoning_effort"]
            .as_str()
            .map(strip)
            .filter(|effort| EFFORTS.contains(effort))
        {
            *entry.1.entry(effort).or_default() += 1;
        }
    }
    let Some((name, (_, efforts))) = models
        .into_iter()
        .max_by_key(|(name, (count, _))| (*count, *name))
    else {
        eprintln!("result=None");
        return None;
    };
    let effort = efforts
        .into_iter()
        .max_by_key(|(effort, count)| (*count, *effort));
    let result = Some((name.to_owned(), effort.map(|(effort, _)| effort.to_owned())));
    eprintln!("result=<redacted>");
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Counts and durations change their unit as they grow.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn shortens_numbers() {
        eprintln!("parameters=none");
        for (count, text) in [
            (999, "999"),
            (1500, "2K"),
            (5_500_000, "5.5M"),
            (150_000_000, "150M"),
            (1_250_000_000, "1.25B"),
            (2_000_000_000, "2B"),
        ] {
            assert_eq!(compact(count), text);
        }
        for (length, text) in [(9.4, "9s"), (359.0, "5m"), (7500.0, "2h05m")] {
            assert_eq!(duration(length), text);
        }
        eprintln!("None");
    }

    /// Identifiers, odd text and the bare harness name are no model names.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn names_only_real_models() {
        eprintln!("parameters=none");
        for (name, shown) in [
            (" Opus 5.6 ", Some("Opus 5.6")),
            ("CODEX", None),
            ("run-123456789012345", None),
            ("a/b", None),
            ("", None),
        ] {
            assert_eq!(
                model(&json!({ "model": name, "kind": "codex" })),
                shown,
                "{name}"
            );
        }
        eprintln!("None");
    }

    /// A running phase counts only with a sign of work.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn counts_working_agents() {
        eprintln!("parameters=none");
        let status = json!({ "entries": [
            { "phase": "RUNNING" }, { "phase": "DONE", "run_active": true }, { "run_active": true }, 5,
            { "phase": "RUNNING", "workflow": { "interaction": { "state": "active" } } },
            { "phase": "RUNNING", "task_time_estimate": { "status": "estimated", "remaining_seconds": 0 } },
        ] });
        assert_eq!(running(&status, &json!({ "total_running": 9 })), Some(3));
        assert_eq!(running(&status, &json!({})), None);
        assert_eq!(running(&json!({}), &json!({ "total_running": 9 })), Some(9));
        eprintln!("None");
    }
}
