//! Codex accounts and the weekly quota kept in reserve.

use crate::nvidia_proxy::translate::truthy;
use crate::pytext;
use crate::state::home_dir;
use crate::tracker::{read_or_empty, text, Object};
use serde_json::Value;
use std::collections::HashSet;
use std::path::Path;

/// One Codex account.
#[derive(Clone, Debug, PartialEq)]
pub struct Account {
    pub id: i64,
    /// CODEX_HOME of the account as it was recorded.
    pub home: String,
}

/// List the accounts in order.
/// Parameters: root - tracker state directory.
/// Returns: the accounts, or only the primary one when none are recorded.
pub fn list(root: &Path) -> Vec<Account> {
    let registry = read_or_empty(&root.join("codex-instances.json"));
    let rows = registry.get("instances").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object);
    let mut accounts: Vec<Account> = rows.filter_map(|row| Some(Account { id: identifier(row.get("id"))?, home: text(row, "home").into() })).collect();
    if accounts.is_empty() {
        accounts.push(Account { id: 1, home: home_dir().join(".codex").to_string_lossy().into_owned() });
    }
    accounts.sort_by_key(|account| account.id);
    accounts
}

/// Read an account number.
/// Parameters: value - number or text.
/// Returns: the positive number, or None.
pub fn identifier(value: Option<&Value>) -> Option<i64> {
    let id = match value? {
        Value::String(text) => pytext::strip(text).parse().ok(),
        other => other.as_i64(),
    };
    id.filter(|id| *id > 0)
}

/// List the accounts whose weekly quota is down to the configured reserve.
/// Parameters: root - tracker state directory; status - published quota; now - epoch seconds.
/// Returns: the account numbers that must not be used.
pub fn below_weekly_floor(root: &Path, status: &Object, now: f64) -> HashSet<i64> {
    let floor = weekly_floor(root);
    let selected = std::env::var("ACC_CODEX_WEEKLY_FLOOR_INSTANCES").unwrap_or_else(|_| "2,3".into());
    let selected: HashSet<i64> = selected.split(',').filter_map(|part| pytext::strip(part).parse().ok()).filter(|id| (1..=9).contains(id)).collect();
    let codex = status.get("clis").and_then(|clis| clis.get("codex")).and_then(Value::as_object);
    let Some(codex) = codex.filter(|codex| floor > 0.0 && codex.get("enabled") != Some(&Value::Bool(false))) else { return HashSet::new() };
    let accounts: Vec<(Option<i64>, &Object)> = match codex.get("instances").filter(|rows| truthy(rows)) {
        Some(rows) => rows.as_array().into_iter().flatten().filter_map(Value::as_object).map(|row| (identifier(row.get("id")), row)).collect(),
        None => vec![(codex.get("selected").map_or(Some(1), |id| identifier(Some(id))), codex)],
    };
    let reserved = accounts.into_iter().filter(|(_, row)| row.get("authenticated") != Some(&Value::Bool(false)));
    reserved.filter_map(|(id, row)| id.filter(|id| selected.contains(id) && is_reserved(row, floor, now))).collect()
}

/// Read the weekly reserve.
/// Parameters: root - tracker state directory.
/// Returns: the percentage to keep, 0 when unset or invalid.
pub fn weekly_floor(root: &Path) -> f64 {
    let saved = || match read_or_empty(&root.join("settings.json")).get("codex_weekly_floor_percent") {
        Some(Value::String(text)) => pytext::strip(text).parse().ok(),
        Some(value) => value.as_f64(),
        None => None,
    };
    let percent = match std::env::var("ACC_CODEX_WEEKLY_FLOOR_PERCENT") {
        Ok(text) => pytext::strip(&text).parse().ok(),
        Err(_) => saved(),
    };
    percent.filter(|percent| (0.0..=100.0).contains(percent)).unwrap_or(0.0)
}

/// Recognize a weekly usage window for forecasts and account reserves.
/// Parameters: label - published window name.
/// Returns: whether the period is a week.
pub fn weekly_label(label: &str) -> bool {
    eprintln!("label={label}");
    let result = matches!(pytext::strip(label).to_lowercase().as_str(), "week" | "weekly" | "7d" | "7-day");
    eprintln!("result={result}");
    result
}

/// Compare the weekly window of an account with the reserve.
/// Parameters: row - published account; floor - percentage to keep; now - epoch seconds.
/// Returns: true while no more than the reserve is left.
fn is_reserved(row: &Object, floor: f64, now: f64) -> bool {
    let windows = row.get("windows").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object);
    let weekly = windows.filter(|window| weekly_label(text(window, "label")));
    let mut readings = weekly.filter_map(|window| Some((window.get("used_percent")?.as_f64().filter(|used| (0.0..=100.0).contains(used))?, window)));
    readings.next().is_some_and(|(used, window)| 100.0 - used <= floor && window.get("resets_at").and_then(Value::as_f64).is_none_or(|reset| reset > now))
}

/// Resolve the home of an account.
/// Parameters: path - CODEX_HOME, maybe with a leading `~`.
/// Returns: the path without symlinks, or as written when it does not exist.
pub fn resolve(path: &str) -> std::path::PathBuf {
    let path = crate::state::expand_home(path, &home_dir());
    path.canonicalize().unwrap_or(path)
}
