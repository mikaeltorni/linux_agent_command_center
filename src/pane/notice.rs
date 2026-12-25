//! Read provider errors and Claude's automatic restart time.

use super::patterns::compile;
use super::question::last;
use crate::pytext::split_lines;
use crate::pytext::strip;
use regex::Regex;
use serde::Serialize;
use std::sync::LazyLock;

/// Final rows searched for notices.
const NOTICE_ROWS: usize = 32;
/// Final rows searched for the restart time.
const RESTART_ROWS: usize = 20;

/// Row that starts with an error of the provider.
static PROVIDER_ERROR: LazyLock<Regex> = LazyLock::new(|| {
    compile(
        concat!(
            r"^\s*(?:(?:■\s*|Error:\s*)(?:API Error|unexpected status|rate limit|",
            r"usage limit|insufficient (?:quota|credits)|quota exceeded|",
            r"error communicating with (?:the )?(?:API|server)|",
            r"stream disconnected|request failed|HTTP\s+[45]\d\d)|API Error:|",
            r"⚠\s+Usage limit reached\b|",
            r"(?:⎿\s*)?(?:you['’]ve|you have) hit your (?:\S+\s+)?limit\b)",
        ),
        true,
        false,
    )
});
/// Claude's row that names the restart time.
static RESTART: LazyLock<Regex> = LazyLock::new(|| {
    compile(
        concat!(
            r"^\s*Continuing automatically at\s+",
            r"(?P<hour>[0-9]{1,2})(?::(?P<minute>[0-9]{2}))?\s*(?P<half>am|pm)?",
            r"(?:\s*\((?P<zone>[A-Za-z0-9_/+.-]+)\))?",
            r"\s*·\s*esc to cancel\b",
        ),
        true,
        false,
    )
});
/// Row that names the time zone of a reset.
static RESET_ZONE: LazyLock<Regex> = LazyLock::new(|| {
    compile(r"\bresets\b[^(\n]*\((?P<zone>[A-Za-z0-9_/+.-]+)\)", true, false)
});

/// Clock time at which Claude continues by itself.
#[derive(Debug, PartialEq, Serialize)]
pub struct Restart {
    /// Hour from 0 to 23.
    hour: u32,
    /// Minute.
    minute: u32,
    /// Time zone name, or empty text for the local zone.
    zone: String,
}

/// Find the latest error row of the provider.
///
/// Parameters: text - plain terminal capture.
/// Returns: the stripped row, or None.
pub fn provider_error(text: &str) -> Option<&str> {
    let rows = split_lines(text);
    let found = last(&rows, NOTICE_ROWS).iter().rev().find(|row| PROVIDER_ERROR.is_match(row));
    found.map(|row| strip(row))
}

/// Read when Claude continues by itself.
///
/// Parameters: text - plain terminal capture.
/// Returns: the clock time, or None without a valid one.
pub fn restart(text: &str) -> Option<Restart> {
    let rows = split_lines(text);
    let time = last(&rows, RESTART_ROWS).iter().rev().find_map(|row| RESTART.captures(row))?;
    let mut hour: u32 = time["hour"].parse().ok()?;
    let minute = match time.name("minute") {
        Some(minute) => Some(minute.as_str().parse::<u32>().ok()?),
        None => None,
    };
    match time.name("half") {
        Some(half) if (1..=12).contains(&hour) => {
            hour = hour % 12 + if half.as_str().eq_ignore_ascii_case("pm") { 12 } else { 0 };
        }
        // Without am or pm, only a full 24-hour time is clear.
        None if minute.is_some() && hour <= 23 => {}
        _ => return None,
    }
    let minute = minute.unwrap_or(0);
    let zone = time.name("zone").map(|zone| zone.as_str().to_owned()).or_else(|| {
        let mut recent = last(&rows, NOTICE_ROWS).iter().rev();
        recent.find_map(|row| RESET_ZONE.captures(row)).map(|found| found["zone"].to_owned())
    });
    (minute <= 59).then(|| Restart { hour, minute, zone: zone.unwrap_or_default() })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The restart row takes its zone from an earlier row when it has none.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_the_restart_time() {
        let text = "limit resets 3pm (Europe/Helsinki)\nContinuing automatically at 12am · esc to cancel";
        let expected = Restart { hour: 0, minute: 0, zone: "Europe/Helsinki".into() };
        assert_eq!(restart(text), Some(expected));
        assert_eq!(restart("Continuing automatically at 15 · esc to cancel"), None);
        assert_eq!(restart("Continuing automatically at 13pm · esc to cancel"), None);
    }

    /// Only a row that starts as a notice is an error.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_the_latest_provider_error() {
        let text = "API Error: one\n  ■ rate limit two \nWe saw API Error: three";
        assert_eq!(provider_error(text), Some("■ rate limit two"));
        assert_eq!(provider_error("Fix the rate limit"), None);
    }
}
