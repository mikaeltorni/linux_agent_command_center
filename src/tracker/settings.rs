//! Commands that read or change the saved settings of the tracker.
use super::{Object, Tracker};
use crate::quota::weekly_floor;
use crate::state::store;
use crate::token_usage::filled;
use serde_json::{json, Value};
use std::io;

const AFK: &str = "afk_timeout_seconds";
const AFK_MUTED: &str = "afk_muted_timeout_seconds";
const FLOOR: &str = "codex_weekly_floor_percent";
const GOAL: &str = "goal_default";

/// New value of a setting.
#[derive(Debug, PartialEq)]
pub enum Change<T> {
    Keep,
    Clear,
    Set(T),
}

/// A command about one setting.
#[derive(Debug, PartialEq)]
pub enum Setting {
    AfkTime { muted: bool, change: Change<i64> },
    WeeklyFloor(Change<f64>),
    /// The action: `status`, `on`, `off` or `toggle`.
    GoalDefault(String),
}

impl Setting {
    /// Read a complete settings command.
    ///
    /// Parameters: words - arguments after the program name.
    /// Returns: the command, or None when the Python program must read the line.
    pub fn parse(words: &[&str]) -> Option<Setting> {
        Some(match words {
            ["afk-time" | "at", rest @ ..] => {
                let muted = rest.contains(&"--muted");
                let rest: Vec<&str> = rest.iter().copied().filter(|word| *word != "--muted").collect();
                Setting::AfkTime { muted, change: change(&rest)? }
            }
            ["cx-weekly-floor", rest @ ..] => Setting::WeeklyFloor(change(rest)?),
            ["goal-default" | "gd"] => Setting::GoalDefault("status".into()),
            ["goal-default" | "gd", action @ ("on" | "off" | "toggle" | "status")] => Setting::GoalDefault(action.to_string()),
            _ => return None,
        })
    }
}

/// Read an optional number or `--clear`.
///
/// Parameters: words - arguments of the setting.
/// Returns: the change, or None for any other words.
fn change<T: std::str::FromStr>(words: &[&str]) -> Option<Change<T>> {
    match words {
        [] => Some(Change::Keep),
        ["--clear"] => Some(Change::Clear),
        [number] => number.parse().ok().map(Change::Set),
        _ => None,
    }
}

/// Run a settings command and print the value in use.
///
/// Parameters: tracker - tracker files; setting - what to do.
/// Returns: 0, 2 for a number out of range, or the file error.
pub fn run(tracker: &Tracker, setting: Setting) -> io::Result<u8> {
    match setting {
        Setting::AfkTime { change: Change::Set(..=0), .. } => {
            eprintln!("AFK timeout must be a positive number of seconds");
            return Ok(2);
        }
        Setting::AfkTime { muted, change } => {
            let key = if muted { AFK_MUTED } else { AFK };
            let settings = store_change(tracker, key, change)?;
            let seconds = settings.get(key).or_else(|| settings.get(AFK)).cloned().unwrap_or(json!(300));
            let label = if muted { "AFK timeout while muted" } else { "AFK timeout" };
            println!("{label}: {} seconds", super::commands::shown(&seconds));
        }
        Setting::WeeklyFloor(Change::Set(percent)) if !(0.0..=100.0).contains(&percent) => {
            eprintln!("Weekly floor must be between 0 and 100 percent.");
            return Ok(2);
        }
        Setting::WeeklyFloor(change) => {
            store_change(tracker, FLOOR, change)?;
            let floor = weekly_floor(&tracker.root);
            let text = if floor == 0.0 { "off".into() } else { format!("{}% remaining", six_digits(floor)) };
            println!("Codex weekly floor: {text}");
        }
        Setting::GoalDefault(action) => {
            let mut enabled = true;
            edit(tracker, |settings| {
                let current = settings.get(GOAL).is_none_or(|value| filled(value));
                enabled = match action.as_str() {
                    "on" => true,
                    "off" => false,
                    "toggle" => !current,
                    _ => current,
                };
                let changes = action != "status";
                if changes {
                    settings.insert(GOAL.into(), enabled.into());
                }
                changes
            })?;
            println!("goal default: {}", if enabled { "on" } else { "off" });
        }
    }
    Ok(0)
}

/// Save one setting.
///
/// Parameters: tracker - tracker files; key - setting; change - its new value.
/// Returns: the settings after the change, or the file error.
fn store_change<T: Into<Value>>(tracker: &Tracker, key: &str, change: Change<T>) -> io::Result<Object> {
    edit(tracker, |settings| match change {
        Change::Keep => false,
        Change::Clear => settings.remove(key).is_some(),
        Change::Set(value) => {
            settings.insert(key.into(), value.into());
            true
        }
    })
}

/// Change the settings file under a lock. A damaged file is an error and stays as it is.
///
/// Parameters: tracker - tracker files; change - edit that returns whether it altered the settings.
/// Returns: the settings after the change, or the file error.
fn edit(tracker: &Tracker, change: impl FnOnce(&mut Object) -> bool) -> io::Result<Object> {
    let mut result = Object::new();
    store::update(&tracker.root.join("settings.json"), &tracker.root.join("settings.lock"), |settings| {
        let changed = change(settings);
        result = settings.clone();
        changed
    })?;
    Ok(result)
}

/// Write a percentage with at most six digits.
///
/// Parameters: number - 0 to 100.
/// Returns: the text without trailing zeros.
fn six_digits(number: f64) -> String {
    format!("{number:.5e}").parse::<f64>().unwrap_or(number).to_string()
}
