//! Quota window summaries and projections shown while the desktop is idle.
use serde::Deserialize;
use std::ffi::CStr;

const YEAR: f64 = 365. * 86400.;
pub(super) const NEUTRAL: &str = "#b6c8d8";

#[derive(Deserialize)]
pub struct Reading {
    now: Option<f64>,
    used: Option<f64>,
    reset: Option<f64>,
    rate: Option<f64>,
    published: Option<f64>,
    flat: bool,
    stale: bool,
    active: bool,
}

impl Reading {
    /// Decode published numeric fields without treating booleans as counts.
    /// Parameters: window - quota publication, now - epoch, stale - outdated flag, active - session activity.
    /// Returns: normalized quota reading.
    pub(super) fn from_window(
        window: &serde_json::Value,
        now: Option<f64>,
        stale: bool,
        active: bool,
    ) -> Self {
        eprintln!("window=<quota> now={now:?} stale={stale} active={active}");
        let result = Self {
            now,
            stale,
            active,
            used: window["used_percent"].as_f64(),
            reset: window["resets_at"].as_f64(),
            published: window["exhaustion_at"].as_f64(),
            rate: window["usage_rate"].as_f64(),
            flat: window["exhaustion_state"] == "flat",
        };
        eprintln!("result=<normalized quota>");
        result
    }
}

/// Render a local reset or projected deadline at dashboard precision.
/// Parameters: epoch - Unix time, remaining - seconds to reset, absent for projections.
/// Returns: local display text when representable.
fn timestamp(epoch: f64, remaining: Option<f64>) -> Option<String> {
    eprintln!("epoch={epoch} remaining={remaining:?}");
    let format = match remaining {
        Some(seconds) if seconds < 86400. => c"%H:%M",
        Some(seconds) if seconds > 7. * 86400. => c"%a %d %b %H:%M",
        _ => c"%a %H:%M",
    };
    let time = epoch.floor() as libc::time_t;
    let mut buffer = [0 as libc::c_char; 128];
    // SAFETY: localtime_r initializes the caller-owned tm on success. A positive
    // strftime length guarantees a terminated string inside the supplied buffer.
    let result = unsafe {
        let mut parts = std::mem::MaybeUninit::<libc::tm>::uninit();
        let ptr = libc::localtime_r(&time, parts.as_mut_ptr());
        if ptr.is_null()
            || !(-1899..=8099).contains(&(*ptr).tm_year)
            || libc::strftime(buffer.as_mut_ptr(), buffer.len(), format.as_ptr(), ptr) == 0
        {
            None
        } else {
            Some(
                CStr::from_ptr(buffer.as_ptr())
                    .to_string_lossy()
                    .into_owned(),
            )
        }
    };
    eprintln!("result={result:?}");
    result
}

/// Format countdowns with seconds below an hour and days after 36 hours.
/// Parameters: seconds - unsigned interval.
/// Returns: compact duration.
fn duration(seconds: f64) -> String {
    eprintln!("seconds={seconds}");
    let hours = seconds as u64 / 3600;
    let result = match hours {
        36.. => format!("{}d{}h", hours / 24, hours % 24),
        1.. => format!("{hours}h{}m", seconds as u64 % 3600 / 60),
        _ => {
            let total = (seconds.ceil() as u64).min(3599);
            format!("{:02}:{:02}", total / 60, total % 60)
        }
    };
    eprintln!("result={result}");
    result
}

/// Compute the last measured pace when the publisher has no current deadline.
/// Parameters: reading - validated numeric fields.
/// Returns: optional seconds to depletion.
fn measured(reading: &Reading) -> Option<f64> {
    eprintln!("reading=<quota>");
    let result = match (reading.rate, reading.used) {
        (Some(rate), Some(used)) if rate > 0. && used < 100. => Some((100. - used) / rate),
        _ => None,
    };
    eprintln!("result={result:?}");
    result
}

/// Keep a future published or measured deadline within the display horizon.
/// Parameters: reading - quota fields.
/// Returns: optional epoch and whether either estimate exceeds one year.
pub fn deadline(reading: &Reading) -> (Option<f64>, bool) {
    eprintln!("reading=<quota>");
    let pace = measured(reading);
    let future = reading
        .now
        .and_then(|now| reading.published.filter(|at| *at > now));
    let candidate = future.or_else(|| reading.now.zip(pace).map(|(now, seconds)| now + seconds));
    let distant = candidate
        .zip(reading.now)
        .is_some_and(|(at, now)| at - now > YEAR);
    let result = (
        candidate.filter(|_| !distant),
        distant || pace.is_some_and(|s| s > YEAR),
    );
    eprintln!("result={result:?}");
    result
}

/// Compare the projected limit with the next reset.
/// Parameters: at - depletion epoch, now - sampled time, reset - reset epoch, when - local depletion clock.
/// Returns: description and warning color.
fn projection(at: f64, now: f64, reset: Option<f64>, when: String) -> (String, &'static str) {
    eprintln!("at={at} now={now} reset={reset:?} when={when}");
    let mut text = format!("Projected limit {when}  ·  {}", duration(at - now));
    let mut color = NEUTRAL;
    if let Some(reset) = reset {
        let delta = at - reset;
        let direction = if delta < 0. {
            "before"
        } else if delta > 0. {
            "after"
        } else {
            "at"
        };
        text.push_str(&format!(" · {} {direction} reset", duration(delta.abs())));
        color = if delta < 0. { "#ff7185" } else { "#42e68b" };
    }
    eprintln!("result=({text},{color})");
    (text, color)
}

/// Present rate details for active sessions.
/// Parameters: reading - sampled quota and session flags.
/// Returns: optional description and display color.
pub fn detail(reading: &Reading) -> (Option<String>, &'static str) {
    eprintln!("reading=<quota>");
    let (at, distant) = deadline(reading);
    let result = if !reading.active {
        (None, NEUTRAL)
    } else if let Some((at, now, when)) = at
        .zip(reading.now)
        .and_then(|(at, now)| timestamp(at, None).map(|when| (at, now, when)))
    {
        let (text, color) = projection(at, now, reading.reset, when);
        (Some(text), color)
    } else {
        let rate = if reading.flat || reading.rate == Some(0.) || distant {
            "0%/h · no depletion"
        } else if reading.stale {
            "unavailable"
        } else {
            "estimating"
        };
        (Some(format!("Observed rate · {rate}")), NEUTRAL)
    };
    eprintln!("result={result:?}");
    result
}

/// Display allowance, countdown and local reset time together.
/// Parameters: reading - quota fields, label - provider window name.
/// Returns: optional summary and rounded remaining percentage.
pub fn summary(reading: &Reading, label: &str) -> (Option<String>, Option<u8>) {
    eprintln!("reading=<quota> label={label}");
    let percent = reading
        .used
        .map(|used| (100. - used).round_ties_even().clamp(0., 100.) as u8);
    let reset = reading
        .reset
        .zip(reading.now)
        .and_then(|(at, now)| timestamp(at, Some(at - now)).map(|when| (when, at - now)));
    let text = if percent.is_none() && reset.is_none() {
        None
    } else {
        let left = percent
            .map(|p| format!("{p}% left"))
            .unwrap_or_else(|| "usage unavailable".into());
        let suffix = if let Some((when, remaining)) = reset {
            let countdown = if remaining <= 0. {
                "reset due".into()
            } else {
                duration(remaining)
            };
            format!("{countdown}  ·  reset {when}")
        } else {
            "reset unavailable".into()
        };
        Some(format!("{label} {left}  ·  {suffix}"))
    };
    eprintln!("result=({text:?},{percent:?})");
    (text, percent)
}
