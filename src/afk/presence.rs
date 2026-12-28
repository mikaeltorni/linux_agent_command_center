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
    let favorite = favorite(state, bar, activity, *now);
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

/// Read the positive active subagent count of one running agent.
///
/// Parameters: agent - published status of one agent.
/// Returns: positive subagent count, or 0 when absent or non-positive.
fn active_subagents(agent: &Map<String, Value>) -> i64 {
    eprintln!("agent=<redacted>");
    let result = agent
        .get("active_subagents")
        .and_then(Value::as_i64)
        .filter(|n| *n > 0)
        .unwrap_or(0);
    eprintln!("result={result}");
    result
}

/// Count the agents and their active subagents at work.
///
/// Parameters: status - agent snapshot; bar - model status.
/// Returns: the number, or None when neither document tells.
fn running(status: &Value, bar: &Value) -> Option<i64> {
    eprintln!("status=<redacted> bar=<redacted>");
    let total = bar["total_running"].as_i64();
    let count = |agents: &mut dyn Iterator<Item = &Value>| -> i64 {
        agents
            .filter_map(Value::as_object)
            .filter(|agent| works(agent))
            .map(|agent| 1 + active_subagents(agent))
            .sum()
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

/// Validate a candidate display model name against its harness kind.
///
/// Parameters: raw - candidate model string; kind - harness kind name.
/// Returns: the trimmed model name, or None when it is missing or not fit to show.
fn valid_model_name<'a>(raw: &'a str, kind: &str) -> Option<&'a str> {
    eprintln!("raw=<redacted> kind={kind:?}");
    let name = strip(raw);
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

/// Read the model of an agent.
///
/// Parameters: agent - row of the model status.
/// Returns: its name, or None when it is missing or not fit to show.
fn model(agent: &Value) -> Option<&str> {
    eprintln!("agent=<redacted>");
    let result = valid_model_name(
        agent["model"].as_str().unwrap_or_default(),
        agent["kind"].as_str().unwrap_or_default(),
    );
    eprintln!("result=<redacted>");
    result
}

/// Read the work timestamp of an agent, preferring last_worked_at and run_started_at over last_activity_at.
///
/// Parameters: agent - row of the model status.
/// Returns: Unix seconds of the agent's latest work, or None when no timestamp is present.
fn work_timestamp(agent: &Value) -> Option<i64> {
    eprintln!("agent=<redacted>");
    let primary = ["last_worked_at", "run_started_at"]
        .iter()
        .filter_map(|key| parse_iso(agent[*key].as_str()?))
        .max();
    let micros = primary.or_else(|| parse_iso(agent["last_activity_at"].as_str()?));
    let result = micros.map(|value| value.div_euclid(1_000_000));
    eprintln!("result={result:?}");
    result
}

/// Read the normalized reasoning effort of an agent.
///
/// Parameters: agent - row of the model status.
/// Returns: a known effort tier, or None when absent or unrecognized.
fn agent_effort(agent: &Value) -> Option<&str> {
    eprintln!("agent=<redacted>");
    let result = agent["reasoning_effort"]
        .as_str()
        .map(strip)
        .filter(|effort| EFFORTS.contains(effort));
    eprintln!("result={result:?}");
    result
}

/// Distribute a harness's usage weight proportionally across its representative agents.
///
/// Parameters: agents - (model, effort, in_24h) rows for one harness; weight - positive usage score;
///     scores - accumulated per-model scores; efforts - accumulated per-model effort scores.
/// Returns: None.
fn distribute_harness_weight(
    agents: &[(&str, Option<&str>, bool)],
    weight: f64,
    scores: &mut BTreeMap<String, f64>,
    efforts: &mut BTreeMap<String, BTreeMap<String, f64>>,
) {
    eprintln!("agents_len={} weight={weight:?}", agents.len());
    let recent_count = agents.iter().filter(|(_, _, in_24h)| *in_24h).count();
    let count = if recent_count > 0 {
        recent_count
    } else {
        agents.len()
    };
    if count > 0 && weight > 0.0 {
        let share_each = weight / count as f64;
        for (model_name, effort, in_24h) in agents {
            if recent_count > 0 && !*in_24h {
                continue;
            }
            *scores.entry((*model_name).to_owned()).or_default() += share_each;
            if let Some(eff) = effort {
                *efforts
                    .entry((*model_name).to_owned())
                    .or_default()
                    .entry((*eff).to_owned())
                    .or_default() += share_each;
            }
        }
    }
    eprintln!("None");
}

/// Collect per-harness recent token totals from a harness-to-days JSON map.
///
/// Parameters: by_harness - JSON object mapping harness kind to date-to-token maps; now - Unix time.
/// Returns: positive token totals keyed by lowercased harness kind.
fn recent_harness_tokens(by_harness: &Value, now: f64) -> BTreeMap<String, i64> {
    eprintln!("by_harness=<redacted> now={now:?}");
    let mut totals = BTreeMap::new();
    for (kind, daily) in by_harness.as_object().into_iter().flatten() {
        let count = recent(daily, now);
        if count > 0 {
            *totals.entry(kind.to_lowercase()).or_default() += count;
        }
    }
    eprintln!("result_len={}", totals.len());
    totals
}

/// Find the model with the highest 24-hour usage (runtime, tokens, then session count fallback).
///
/// Parameters: state - state folder; bar - model status; activity - daily activity; now - Unix time.
/// Returns: its name and highest-usage effort; ties break deterministically by name.
fn favorite(
    state: &Path,
    bar: &Value,
    activity: &Value,
    now: f64,
) -> Option<(String, Option<String>)> {
    eprintln!("state={state:?} bar=<redacted> activity=<redacted> now={now:?}");
    let now_secs = now.floor() as i64;
    let mut scores: BTreeMap<String, f64> = BTreeMap::new();
    let mut efforts: BTreeMap<String, BTreeMap<String, f64>> = BTreeMap::new();
    let mut recorded_by_kind: BTreeMap<String, f64> = BTreeMap::new();
    let sampled = read(&state.join("daily_agent_runtime.json"));

    // Step A: exact per-model 24h runtime from daily_agent_runtime.json -> daily_models.
    for (day, models_val) in sampled["daily_models"].as_object().into_iter().flatten() {
        let weight = share(day, now);
        if weight <= 0.0 {
            continue;
        }
        for (raw_name, entry) in models_val.as_object().into_iter().flatten() {
            let kind = strip(entry["kind"].as_str().unwrap_or_default()).to_lowercase();
            let Some(name) = valid_model_name(raw_name, &kind) else {
                continue;
            };
            let Some(secs) = seconds(&entry["seconds"]).filter(|value| *value > 0.0) else {
                continue;
            };
            let weighted = secs * weight;
            *scores.entry(name.to_owned()).or_default() += weighted;
            if !kind.is_empty() {
                *recorded_by_kind.entry(kind).or_default() += weighted;
            }
            for (raw_eff, eff_val) in entry["efforts"].as_object().into_iter().flatten() {
                let eff = strip(raw_eff);
                if EFFORTS.contains(&eff) {
                    if let Some(eff_secs) = seconds(eff_val).filter(|value| *value > 0.0) {
                        *efforts
                            .entry(name.to_owned())
                            .or_default()
                            .entry(eff.to_owned())
                            .or_default() += eff_secs * weight;
                    }
                }
            }
        }
    }

    // Group bar agents by harness kind with their valid model, effort, and 24h work status.
    let mut agents_by_kind: BTreeMap<String, Vec<(&str, Option<&str>, bool)>> = BTreeMap::new();
    for provider in bar["providers"].as_array().into_iter().flatten() {
        let provider_kind = strip(provider["kind"].as_str().unwrap_or_default()).to_lowercase();
        for agent in provider["agents"].as_array().into_iter().flatten() {
            let Some(name) = model(agent) else { continue };
            let kind = {
                let agent_kind = strip(agent["kind"].as_str().unwrap_or_default()).to_lowercase();
                if agent_kind.is_empty() {
                    provider_kind.clone()
                } else {
                    agent_kind
                }
            };
            let in_24h = work_timestamp(agent)
                .is_some_and(|last| (now_secs - DAY..=now_secs).contains(&last));
            agents_by_kind
                .entry(kind)
                .or_default()
                .push((name, agent_effort(agent), in_24h));
        }
    }

    // Step B: remaining per-harness 24h runtime from activity or sampled daily ledger.
    let mut harness_runtime: BTreeMap<String, f64> = BTreeMap::new();
    let mut covered_day_kind: std::collections::BTreeSet<(String, String)> =
        std::collections::BTreeSet::new();
    for (day, kinds) in activity["daily"]["runtime_by_harness"]
        .as_object()
        .into_iter()
        .flatten()
    {
        let weight = share(day, now);
        if weight <= 0.0 {
            continue;
        }
        for (kind, cell) in kinds.as_object().into_iter().flatten() {
            let kind_lc = kind.to_lowercase();
            if let Some(secs) = seconds(&cell["seconds"]).filter(|value| *value > 0.0) {
                *harness_runtime.entry(kind_lc.clone()).or_default() += secs * weight;
                covered_day_kind.insert((day.clone(), kind_lc));
            }
        }
    }
    for (day, kinds) in sampled["daily"].as_object().into_iter().flatten() {
        let weight = share(day, now);
        if weight <= 0.0 {
            continue;
        }
        for (kind, val) in kinds.as_object().into_iter().flatten() {
            let kind_lc = kind.to_lowercase();
            if covered_day_kind.contains(&(day.clone(), kind_lc.clone())) {
                continue;
            }
            if let Some(secs) = seconds(val).filter(|value| *value > 0.0) {
                *harness_runtime.entry(kind_lc).or_default() += secs * weight;
            }
        }
    }
    for (kind, harness_seconds) in harness_runtime {
        let recorded = recorded_by_kind.get(&kind).copied().unwrap_or(0.0);
        let extra = (harness_seconds - recorded).max(0.0);
        if extra > 0.0 {
            if let Some(kind_agents) = agents_by_kind.get(&kind) {
                distribute_harness_weight(kind_agents, extra, &mut scores, &mut efforts);
            }
        }
    }

    // Step C: per-harness 24h tokens fallback when no runtime was attributed to any model.
    if scores.is_empty() {
        let token_doc = read(&state.join("daily_token_usage.json"));
        let mut harness_tokens = recent_harness_tokens(&token_doc["daily_by_harness"], now);
        if harness_tokens.is_empty() {
            harness_tokens =
                recent_harness_tokens(&activity["daily"]["tokens_by_harness"], now);
        }
        for (kind, count) in harness_tokens {
            if count > 0 {
                if let Some(kind_agents) = agents_by_kind.get(&kind) {
                    distribute_harness_weight(kind_agents, count as f64, &mut scores, &mut efforts);
                }
            }
        }
    }

    // Step D: session-count fallback for minimal fixtures with only model_status_bar.json.
    if scores.is_empty() {
        for (name, effort, in_24h) in agents_by_kind.values().flatten() {
            if !*in_24h {
                continue;
            }
            *scores.entry((*name).to_owned()).or_default() += 1.0;
            if let Some(eff) = effort {
                *efforts
                    .entry((*name).to_owned())
                    .or_default()
                    .entry((*eff).to_owned())
                    .or_default() += 1.0;
            }
        }
    }

    let Some((name, _)) = scores.into_iter().max_by(|(a_name, a_score), (b_name, b_score)| {
        a_score.total_cmp(b_score).then_with(|| a_name.cmp(b_name))
    }) else {
        eprintln!("result=None");
        return None;
    };
    let effort = efforts.remove(&name).and_then(|map| {
        map.into_iter()
            .max_by(|(a_eff, a_score), (b_eff, b_score)| {
                a_score.total_cmp(b_score).then_with(|| a_eff.cmp(b_eff))
            })
            .map(|(eff, _)| eff)
    });
    let result = Some((name, effort));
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

    /// Build a temporary state directory for presence tests.
    ///
    /// Parameters: label - unique suffix for the directory name.
    /// Returns: path to the created temporary directory.
    fn temp_state(label: &str) -> PathBuf {
        eprintln!("label={label:?}");
        let dir = std::env::temp_dir().join(format!(
            "acc-presence-{label}-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        std::fs::create_dir_all(&dir).unwrap();
        eprintln!("result={dir:?}");
        dir
    }

    /// Higher 24h harness runtime beats a larger count of open sessions.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn favorite_ranks_by_harness_runtime_over_session_count() {
        eprintln!("parameters=none");
        let dir = temp_state("harness-runtime");
        let now = from_local((days("2026-12-26").unwrap() * DAY + 12 * 3600) as f64);
        let stamp = "2026-12-26T10:00:00Z";
        let bar = json!({
            "providers": [
                {
                    "kind": "antigravity",
                    "agents": [
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "reasoning_effort": "high", "last_worked_at": stamp },
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "reasoning_effort": "high", "last_worked_at": stamp },
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "reasoning_effort": "high", "last_worked_at": stamp },
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "reasoning_effort": "high", "last_worked_at": stamp },
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "reasoning_effort": "high", "last_worked_at": stamp }
                    ]
                },
                {
                    "kind": "vibe",
                    "agents": [
                        { "model": "Mistral 5 Flash", "kind": "vibe", "last_worked_at": stamp }
                    ]
                }
            ]
        });
        let activity = json!({
            "daily": {
                "runtime_by_harness": {
                    "2026-12-26": {
                        "antigravity": { "seconds": 4300 },
                        "vibe": { "seconds": 15800 }
                    }
                }
            }
        });
        let req: Request = serde_json::from_value(json!({
            "state": dir,
            "status": {},
            "bar": bar,
            "activity": activity,
            "now": now
        }))
        .unwrap();
        let text = line(&req).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(text.ends_with("| Mistral 5 Flash as favourite model"), "{text}");
        eprintln!("None");
    }

    /// Exact daily_models runtime beats another model in the same harness and picks the top effort.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn favorite_uses_daily_models_and_effort_runtime() {
        eprintln!("parameters=none");
        let dir = temp_state("daily-models");
        let now = from_local((days("2026-12-26").unwrap() * DAY + 12 * 3600) as f64);
        let stamp = "2026-12-26T10:00:00Z";
        std::fs::write(
            dir.join("daily_agent_runtime.json"),
            serde_json::to_string(&json!({
                "daily": { "2026-12-26": { "codex": 10000.0 } },
                "daily_models": {
                    "2026-12-26": {
                        "GPT-6.3 Astra": {
                            "seconds": 8000.0,
                            "kind": "codex",
                            "efforts": { "low": 1000.0, "high": 7000.0 }
                        },
                        "GPT-6.1 Sol": {
                            "seconds": 2000.0,
                            "kind": "codex",
                            "efforts": { "max": 2000.0 }
                        }
                    }
                }
            }))
            .unwrap(),
        )
        .unwrap();
        let bar = json!({
            "providers": [{
                "kind": "codex",
                "agents": [
                    { "model": "GPT-6.1 Sol", "kind": "codex", "reasoning_effort": "max", "last_worked_at": stamp },
                    { "model": "GPT-6.1 Sol", "kind": "codex", "reasoning_effort": "max", "last_worked_at": stamp },
                    { "model": "GPT-6.1 Sol", "kind": "codex", "reasoning_effort": "max", "last_worked_at": stamp },
                    { "model": "GPT-6.3 Astra", "kind": "codex", "reasoning_effort": "low", "last_worked_at": stamp }
                ]
            }]
        });
        let req: Request = serde_json::from_value(json!({
            "state": dir,
            "status": {},
            "bar": bar,
            "activity": {},
            "now": now
        }))
        .unwrap();
        let text = line(&req).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(
            text.ends_with("| GPT-6.3 Astra (high) as favourite model"),
            "{text}"
        );
        eprintln!("None");
    }

    /// A refreshed last_activity_at does not revive a session whose last_worked_at is over 24h old.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn favorite_ignores_stale_last_activity_at_when_last_worked_at_is_old() {
        eprintln!("parameters=none");
        let dir = temp_state("stale-activity");
        let now = from_local((days("2026-12-26").unwrap() * DAY + 12 * 3600) as f64);
        let recent_stamp = "2026-12-26T10:00:00Z";
        let old_stamp = "2026-12-10T10:00:00Z";
        let bar = json!({
            "providers": [{
                "kind": "antigravity",
                "agents": [
                    { "model": "Gemini 4 Neon", "kind": "antigravity", "last_worked_at": old_stamp, "last_activity_at": recent_stamp },
                    { "model": "Gemini 4 Neon", "kind": "antigravity", "last_worked_at": old_stamp, "last_activity_at": recent_stamp },
                    { "model": "Gemini 4 Neon", "kind": "antigravity", "last_worked_at": old_stamp, "last_activity_at": recent_stamp }
                ]
            }, {
                "kind": "vibe",
                "agents": [
                    { "model": "Mistral 5 Flash", "kind": "vibe", "last_worked_at": recent_stamp, "last_activity_at": recent_stamp }
                ]
            }]
        });
        let req: Request = serde_json::from_value(json!({
            "state": dir,
            "status": {},
            "bar": bar,
            "activity": {},
            "now": now
        }))
        .unwrap();
        let text = line(&req).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(text.ends_with("| Mistral 5 Flash as favourite model"), "{text}");
        eprintln!("None");
    }

    /// Per-harness 24h tokens break ties and rank models when runtime data is absent.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn favorite_falls_back_to_harness_tokens_when_runtime_absent() {
        eprintln!("parameters=none");
        let dir = temp_state("tokens-fallback");
        let now = from_local((days("2026-12-26").unwrap() * DAY + 12 * 3600) as f64);
        let stamp = "2026-12-26T10:00:00Z";
        std::fs::write(
            dir.join("daily_token_usage.json"),
            serde_json::to_string(&json!({
                "daily": { "2026-12-26": 1_700_000_000 },
                "daily_by_harness": {
                    "antigravity": { "2026-12-26": 40_000_000 },
                    "vibe": { "2026-12-26": 1_660_000_000 }
                }
            }))
            .unwrap(),
        )
        .unwrap();
        let bar = json!({
            "providers": [
                {
                    "kind": "antigravity",
                    "agents": [
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "last_worked_at": stamp },
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "last_worked_at": stamp },
                        { "model": "Gemini 4 Neon", "kind": "antigravity", "last_worked_at": stamp }
                    ]
                },
                {
                    "kind": "vibe",
                    "agents": [
                        { "model": "Mistral 5 Flash", "kind": "vibe", "last_worked_at": stamp }
                    ]
                }
            ]
        });
        let req: Request = serde_json::from_value(json!({
            "state": dir,
            "status": {},
            "bar": bar,
            "activity": {},
            "now": now
        }))
        .unwrap();
        let text = line(&req).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(text.ends_with("| Mistral 5 Flash as favourite model"), "{text}");
        eprintln!("None");
    }

    /// Minimal model_status_bar-only fixtures still fall back to 24h session counts.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn favorite_falls_back_to_session_count_without_usage_files() {
        eprintln!("parameters=none");
        let dir = temp_state("session-fallback");
        let now = from_local((days("2026-12-26").unwrap() * DAY + 12 * 3600) as f64);
        let stamp = "2026-12-26T10:00:00Z";
        let bar = json!({
            "providers": [{
                "kind": "codex",
                "agents": [
                    { "model": "GPT-6.2 Sol", "kind": "codex", "reasoning_effort": "high", "last_activity_at": stamp },
                    { "model": "GPT-6.2 Sol", "kind": "codex", "reasoning_effort": "high", "last_activity_at": stamp },
                    { "model": "Other Model", "kind": "codex", "reasoning_effort": "low", "last_activity_at": stamp }
                ]
            }]
        });
        let req: Request = serde_json::from_value(json!({
            "state": dir,
            "status": {},
            "bar": bar,
            "activity": {},
            "now": now
        }))
        .unwrap();
        let text = line(&req).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(
            text.ends_with("| GPT-6.2 Sol (high) as favourite model"),
            "{text}"
        );
        eprintln!("None");
    }

    /// Active subagents on running agents add to the running total without explicit mention.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn counts_active_subagents_on_running_agents() {
        eprintln!("parameters=none");
        let dir = temp_state("subagent-running-count");
        let now = from_local((days("2026-12-26").unwrap() * DAY + 12 * 3600) as f64);
        let status = json!({ "by_note_id": {
            "a": { "phase": "RUNNING", "active_turn": true, "active_subagents": 2 },
            "b": { "phase": "RUNNING", "run_active": true, "active_subagents": 0 },
            "c": { "phase": "RUNNING", "active_turn": true, "active_subagents": -3 },
            "d": { "phase": "RUNNING", "active_turn": true, "active_subagents": "2" },
            "idle": { "phase": "DONE", "active_subagents": 4 },
            "rate": { "phase": "RATE", "active_turn": true, "active_subagents": 5 },
            "unproven": { "phase": "RUNNING", "active_subagents": 3 },
        } });
        assert_eq!(running(&status, &json!({})), Some(6));
        let req: Request = serde_json::from_value(json!({
            "state": dir,
            "status": status,
            "bar": {},
            "activity": {},
            "now": now
        }))
        .unwrap();
        let text = line(&req).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(text.starts_with("6 running | "), "{text}");
        assert!(!text.to_lowercase().contains("subagent"), "{text}");
        eprintln!("None");
    }
}
