//! Decide from published readings whether a Codex quota window is running.
//!
//! An unused window reports a reset time that moves along with the clock. A
//! running one reports a fixed time, so two readings tell them apart.

use super::accounts::Account;
use crate::nvidia_proxy::translate::truthy;
use crate::tracker::{flag, text, Object};
use serde_json::Value;
use std::collections::BTreeMap;

/// Source name of readings that Codex reports itself; the others come from a terminal.
const METADATA: &str = "codex_metadata";

/// State of one window.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum State {
    Unknown,
    Idle,
    /// Rounded reading after reset carrying usage. Only an explicit refresh starts this window.
    EndedWithUsage,
    Rolling,
    /// Full, with a reset time that needs a second reading.
    Observe,
}

/// One reading of one window.
#[derive(Clone, Debug, PartialEq)]
pub struct Reading {
    pub state: State,
    pub reset: Option<f64>,
    pub at: f64,
    pub source: String,
}

impl Reading {
    /// Tell whether Codex reported the reading itself.
    /// Parameters: self - window reading.
    /// Returns: false for readings from a terminal, whose reset times are rounded.
    pub fn is_precise(&self) -> bool {
        eprintln!("self={self:?}");
        let result = self.source == METADATA;
        eprintln!("result={result}");
        result
    }
}

/// The windows of one account by label.
pub type Sample = BTreeMap<String, Reading>;

/// Read the windows of an account.
/// Parameters: status - published quota; account - account to find; now - epoch seconds.
/// Returns: its windows, empty when the status has no current reading.
pub fn sample(status: &Object, account: &Account, now: f64) -> Sample {
    let Some(codex) = status.get("clis").and_then(|clis| clis.get("codex")).and_then(Value::as_object) else { return Sample::new() };
    let is_account = |value: Option<&Value>| match value {
        Some(Value::String(text)) => *text == account.id.to_string(),
        Some(value) => value.as_i64() == Some(account.id),
        None => false,
    };
    let entry = match codex.get("instances").and_then(Value::as_array) {
        Some(rows) => {
            let mut found = rows.iter().filter_map(Value::as_object).filter(|row| is_account(row.get("id")));
            found.next().filter(|_| found.next().is_none())
        }
        None => Some(codex).filter(|codex| if codex.contains_key("selected") { is_account(codex.get("selected")) } else { account.id == 1 }),
    };
    let Some(entry) = entry else { return Sample::new() };
    if !entry.contains_key("timer_windows") {
        return readings(entry, account, now, false);
    }
    let mut timer = Object::new();
    for (key, name) in [("home", "timer_home"), ("observed_at", "timer_observed_at"), ("windows", "timer_windows")] {
        timer.insert(key.into(), entry.get(name).cloned().unwrap_or_default());
    }
    timer.insert("source".into(), METADATA.into());
    let mut result = if flag(&timer, "home") { readings(&timer, account, now, true) } else { Sample::new() };
    if !result.is_empty() {
        for (label, latest) in readings(entry, account, now, false) {
            if let Some(reading) = result.get_mut(&label).filter(|reading| latest.state == State::Rolling && latest.at > reading.at) {
                *reading = latest;
            }
        }
    }
    result
}

/// Read the windows of one published entry.
/// Parameters: entry - published account; account - expected account; now - epoch seconds;
///   exact - whether Codex reported the windows itself.
/// Returns: its windows, empty for an old, failed or foreign entry.
fn readings(entry: &Object, account: &Account, now: f64, exact: bool) -> Sample {
    let mut result = Sample::new();
    let foreign = !account.home.is_empty() && flag(entry, "home") && text(entry, "home") != account.home;
    let observed = entry.get("observed_at").and_then(Value::as_f64).filter(|at| (0.0..=300.0).contains(&(now - at)));
    let Some(at) = observed.filter(|_| !foreign && !flag(entry, "error") && !flag(entry, "stale")) else { return result };
    let source = text(entry, "source").to_string();
    for window in entry.get("windows").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object) {
        let duration = match text(window, "label") {
            "5h" => 18_000.0,
            "week" => 604_800.0,
            _ => continue,
        };
        let (state, reset) = classify(window, duration, at, now, exact);
        // Two windows with one label cannot be told apart.
        result
            .entry(text(window, "label").to_string())
            .and_modify(|reading| (reading.state, reading.reset) = (State::Unknown, None))
            .or_insert(Reading { state, reset, at, source: source.clone() });
    }
    result
}

/// Judge one reading of a window.
/// Parameters: window - published window; duration - its length in seconds; at - time of the reading;
///   now - epoch seconds; exact - whether Codex reported it itself.
/// Returns: the state and the reset time.
fn classify(window: &Object, duration: f64, at: f64, now: f64, exact: bool) -> (State, Option<f64>) {
    let Some(used) = window.get("used_percent").and_then(Value::as_f64).filter(|used| (0.0..=100.0).contains(used)) else { return (State::Unknown, None) };
    let Some(reset) = window.get("resets_at").and_then(Value::as_f64).filter(|reset| *reset > 0.0) else {
        let never_started = exact && used == 0.0 && window.get("resets_at").is_some_and(Value::is_null);
        return (if never_started { State::Idle } else { State::Unknown }, None);
    };
    if reset <= at {
        return (if exact || used == 0.0 { State::Idle } else { State::EndedWithUsage }, Some(reset));
    }
    let state = match () {
        () if reset <= now || reset - at > duration + 180.0 => State::Unknown,
        () if used > 0.0 => State::Rolling,
        () => State::Observe,
    };
    (state, Some(reset))
}

/// Compare a sample with the one before it.
/// Parameters: prior - earlier sample; latest - new sample.
/// Returns: the labels of idle windows, and the sample to compare with next time.
pub fn compare(mut prior: Sample, latest: Sample) -> (Vec<String>, Sample) {
    let mut idle = Vec::new();
    let mut retained = Sample::new();
    for (label, second) in latest {
        let first = prior.remove(&label).filter(|_| second.state == State::Observe);
        let state = first.as_ref().map_or(second.state, |first| settle(first, &second));
        if state == State::Idle {
            idle.push(label.clone());
        }
        // Keep the older reading until the two are far enough apart to decide.
        let minimum = if second.source == METADATA { 45.0 } else { 180.0 };
        let keep = first.filter(|first| first.source == second.source && second.at - first.at < minimum);
        retained.insert(label, keep.unwrap_or(second));
    }
    (idle, retained)
}

/// Decide between two readings of a full window by how far its reset time moved.
/// Parameters: first - earlier reading; second - later reading.
/// Returns: the state, Unknown while undecided.
pub fn settle(first: &Reading, second: &Reading) -> State {
    let (Some(from), Some(to)) = (first.reset, second.reset) else { return State::Unknown };
    if first.source != second.source {
        return State::Unknown;
    }
    let elapsed = second.at - first.at;
    let drift = to - from;
    // Whether the reset time moved at least this far, and with the clock.
    let moves = |least: f64, error: f64| drift >= least && (drift - elapsed).abs() <= error;
    let metadata = second.source == METADATA;
    if metadata && first.state == State::Observe && elapsed >= 5.0 && moves(3.0, 2.0) {
        return State::Idle;
    }
    let (minimum, fixed, least, error) = if metadata { (45.0, 5.0, 30.0, 20.0) } else { (180.0, 60.0, 120.0, 65.0) };
    match () {
        () if elapsed < minimum => State::Unknown,
        () if drift.abs() <= fixed => State::Rolling,
        () if moves(least, error) => State::Idle,
        () => State::Unknown,
    }
}

/// Read a published flag that must be exactly true.
/// Parameters: entry - published entry; key - field name.
/// Returns: whether the field is true.
pub fn is_true(entry: &Object, key: &str) -> bool {
    entry.get(key).is_some_and(|value| value.is_boolean() && truthy(value))
}
