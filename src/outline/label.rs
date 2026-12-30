//! Writes the short texts on a terminal's title row.

use crate::monitor_trace as eprintln;
use super::glow::Rgb;
use regex::Regex;
use std::sync::LazyLock;

pub const BACKGROUND: Rgb = [0x14, 0x14, 0x18];
const NUMBERED_FAILOVER_BACKGROUND: Rgb = [0x0d, 0x39, 0x35];

/// Rate limit or account shown at the left.
#[derive(Clone, Debug, PartialEq)]
pub struct Banner {
    pub prefix: String,
    /// Reset time in Unix seconds, 0 without one.
    pub deadline: i64,
    pub color: Rgb,
    /// The user chose this account first.
    pub preferred: bool,
    /// Account that takes over, such as `CX2`; may be empty.
    pub fallback: String,
}

/// Parts of an account banner such as `CX1→2∞ · 40%`.
struct Account<'a> {
    identity: &'a str,
    /// Harness of the account in use, only when the banner names it.
    family: &'a str,
    /// Number of the account in use, empty without a failover.
    number: &'a str,
    forever: bool,
    status: &'a str,
}

/// Read an account banner.
///
/// Parameters: prefix - banner text.
/// Returns: its parts, or nothing for other text.
fn account(prefix: &str) -> Option<Account<'_>> {
    static SHAPE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^([A-Z]{2}[1-9][0-9]*)(?:→([A-Z]{2})?([1-9][0-9]*))?(∞)?( · .*)?$").expect("valid pattern")
    });
    let found = SHAPE.captures(prefix)?;
    let part = |index| found.get(index).map_or("", |part| part.as_str());
    let result =
        Account { identity: part(1), family: part(2), number: part(3), forever: !part(4).is_empty(), status: part(5) };
    // Only Codex accounts may name a number alone.
    (result.number.is_empty() || !result.family.is_empty() || result.identity.starts_with("CX")).then_some(result)
}

impl Banner {
    /// Add the account that takes over to the text.
    ///
    /// Parameters: self - banner.
    /// Returns: the text without a countdown.
    fn caption(&self) -> String {
        let parts = account(&self.prefix).filter(|parts| !self.fallback.is_empty() && parts.number.is_empty());
        let Some(Account { identity, forever, status, .. }) = parts else { return self.prefix.clone() };
        // Within Codex the number is enough.
        let short = self.fallback.strip_prefix("CX").filter(|_| identity.starts_with("CX"));
        let target = if self.fallback == identity { "" } else { short.unwrap_or(&self.fallback) };
        let arrow = if target.is_empty() { "" } else { "→" };
        format!("{identity}{arrow}{target}{}{status}", if forever { "∞" } else { "" })
    }

    /// Write the banner.
    ///
    /// Parameters: self - banner; now - Unix time.
    /// Returns: the text, with the remaining time when a reset is known.
    pub fn text(&self, now: f64) -> String {
        let mut text = self.caption();
        if self.deadline != 0 {
            text += &format!(" {}", countdown(self.deadline as f64 - now));
        }
        text.trim().to_string()
    }

    /// Choose the background; a failover has the color of its harness.
    ///
    /// Parameters: self - banner.
    /// Returns: the color.
    pub fn background(&self) -> Rgb {
        let caption = self.caption();
        let Some(parts) = account(&caption).filter(|parts| !parts.number.is_empty()) else { return BACKGROUND };
        let family = if parts.family.is_empty() { "CX" } else { parts.family };
        if format!("{family}{}", parts.number) == parts.identity {
            return BACKGROUND;
        }
        match parts.family {
            "" => NUMBERED_FAILOVER_BACKGROUND,
            "CX" => [0x21, 0x36, 0x68],
            "VB" => [0x55, 0x2c, 0x15],
            "CC" => [0x54, 0x26, 0x3b],
            "GK" => [0x35, 0x2d, 0x4c],
            "OC" => [0x27, 0x39, 0x21],
            "OA" => [0x4b, 0x39, 0x18],
            _ => BACKGROUND,
        }
    }

    /// Tell whether the account keeps switching.
    ///
    /// Parameters: self - banner.
    /// Returns: true for a banner with the endless mark.
    pub fn cycles(&self) -> bool {
        account(&self.prefix).is_some_and(|parts| parts.forever)
    }
}

/// Write the time until a reset, finer as it comes closer.
///
/// Parameters: seconds - remaining time.
/// Returns: text such as `2d 3h`, `4h59m`, `42m`, `9m12s` or `42s`.
fn countdown(seconds: f64) -> String {
    let total = seconds.max(0.0) as i64;
    let (days, hours, minutes, seconds) = (total / 86_400, total / 3600 % 24, total / 60 % 60, total % 60);
    match (days, hours, minutes) {
        (1.., _, _) => format!("{days}d {hours}h"),
        (_, 1.., _) => format!("{hours}h{minutes:02}m"),
        (_, _, 10..) => format!("{minutes}m"),
        (_, _, 1..) => format!("{minutes}m{seconds:02}s"),
        _ => format!("{seconds}s"),
    }
}

/// What the time at the right counts.
#[derive(Clone, Copy, Debug, PartialEq, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    /// Time since the last activity.
    Ago,
    /// Running clock.
    Run,
    /// Time until a queued prompt can run.
    Wait,
    /// Stopped clock; `since` holds its seconds.
    Pause,
}

/// Work time shown at the right.
#[derive(Clone, Debug, PartialEq)]
pub struct Age {
    pub since: i64,
    pub color: Rgb,
    pub mode: Mode,
    pub behind: i64,
    pub unpushed: i64,
    pub estimate: String,
    /// Antigravity launch whose own record overrides the clock; may be empty.
    pub launch: String,
    pub native_start: i64,
}

impl Age {
    /// Write the work time with its forecast and commit counts.
    ///
    /// Parameters: self - age; now - Unix time.
    /// Returns: the text, empty without a start time.
    pub fn text(&self, now: f64) -> String {
        eprintln!("self=<age> now={now}");
        let mut text = time_token(self.mode, self.since, now);
        if text.is_empty() {
            eprintln!("result=empty");
            return text;
        }
        if matches!(self.mode, Mode::Run | Mode::Wait) {
            if let Some(estimate) = estimate(&self.estimate) {
                text += &format!(" · {estimate}");
            }
        }
        let result = with_counts(text, self.unpushed, self.behind);
        eprintln!("result={result}");
        result
    }
}

/// Render the undecorated time for a terminal mode.
/// Parameters: mode - clock behavior; since - instant or paused duration; now - Unix time.
/// Returns: clock or age text, empty for an unknown instant.
pub(super) fn time_token(mode: Mode, since: i64, now: f64) -> String {
    eprintln!("mode={mode:?} since={since} now={now}");
    let passed = (now - since as f64).max(0.0) as i64;
    let result = match mode {
        Mode::Pause => clock(since),
        Mode::Wait => format!("-{}", clock((since as f64 - now).max(0.0) as i64)),
        _ if since <= 0 => String::new(),
        Mode::Run => clock(passed),
        Mode::Ago => format!("{} ago", compact(passed)),
    };
    eprintln!("result={result}");
    result
}

/// Prefix a nonempty clock with positive local and upstream commit counts.
/// Parameters: text - clock token; unpushed - local commits; behind - upstream commits.
/// Returns: clock with applicable badges in display order.
pub(super) fn with_counts(text: String, unpushed: i64, behind: i64) -> String {
    eprintln!("text=<clock> unpushed={unpushed} behind={behind}");
    let counts = [("↑", unpushed), ("↓", behind)];
    let badges: Vec<String> =
        counts.iter().filter(|(_, count)| *count > 0).map(|(arrow, count)| format!("{arrow}{count}")).collect();
    let result = if badges.is_empty() || text.is_empty() { text } else { format!("{} · {text}", badges.join(" ")) };
    eprintln!("result=<clock bytes={}>", result.len());
    result
}

/// Write a running clock.
///
/// Parameters: seconds - passed time.
/// Returns: `M:SS`, or `H:MM:SS` from one hour.
pub(crate) fn clock(seconds: i64) -> String {
    eprintln!("seconds={seconds}");
    let seconds = seconds.max(0);
    let (hours, minutes, seconds) = (seconds / 3600, seconds / 60 % 60, seconds % 60);
    let result = if hours > 0 { format!("{hours}:{minutes:02}:{seconds:02}") } else { format!("{minutes}:{seconds:02}") };
    eprintln!("result={result}");
    result
}

/// Write a duration in its largest unit.
///
/// Parameters: seconds - duration.
/// Returns: text such as `42s`, `5m`, `3h` or `2d`.
pub(super) fn compact(seconds: i64) -> String {
    eprintln!("seconds={seconds}");
    let seconds = seconds.max(0);
    let result = match seconds {
        ..60 => format!("{seconds}s"),
        60..3600 => format!("{}m", seconds / 60),
        3600..86_400 => format!("{}h", seconds / 3600),
        _ => format!("{}d", seconds / 86_400),
    };
    eprintln!("result={result}");
    result
}

/// Accept a forecast that says how much time is left.
///
/// Parameters: label - forecast text, possibly with details after a dot.
/// Returns: text such as `~1h 20m left`, or nothing for other text.
pub fn estimate(label: &str) -> Option<String> {
    static SHAPE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^(~(?:[0-9]+h(?: [0-9]+m)?|[0-9]+m) left)(?: · .*)?$").expect("valid pattern")
    });
    let label = label.split_whitespace().collect::<Vec<_>>().join(" ");
    SHAPE.captures(&label).map(|found| found[1].to_string())
}
