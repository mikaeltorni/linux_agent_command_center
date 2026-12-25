//! Dates without a time library.

use std::time::{SystemTime, UNIX_EPOCH};

/// Format the UTC date of a day number.
/// Parameters: days - days since 1970-01-01.
/// Returns: the date as YYYY-MM-DD.
pub fn date(days: i64) -> String {
    // Howard Hinnant's civil-from-days algorithm.
    let shifted = days + 719_468;
    let era = shifted.div_euclid(146_097);
    let day_of_era = shifted.rem_euclid(146_097);
    let year_of_era = (day_of_era - day_of_era / 1460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let shifted_month = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * shifted_month + 2) / 5 + 1;
    let month = if shifted_month < 10 { shifted_month + 3 } else { shifted_month - 9 };
    let year = year_of_era + era * 400 + i64::from(month <= 2);
    format!("{year:04}-{month:02}-{day:02}")
}

/// Format a time the way Python's `datetime.isoformat` does in UTC.
/// Parameters: seconds - epoch seconds.
/// Returns: the text, with microseconds unless they are zero.
pub fn iso_time(seconds: f64) -> String {
    // Python rounds the fraction alone, which keeps more of its digits.
    iso_micros(seconds.trunc() as i64 * 1_000_000 + (seconds.fract() * 1e6).round_ties_even() as i64)
}

/// Format a whole number of microseconds.
/// Parameters: micros - microseconds since the epoch.
/// Returns: the text, with microseconds unless they are zero.
pub fn iso_micros(micros: i64) -> String {
    let (total, fraction) = (micros.div_euclid(1_000_000), micros.rem_euclid(1_000_000));
    let (day, second) = (total.div_euclid(86_400), total.rem_euclid(86_400));
    let fraction = if fraction == 0 { String::new() } else { format!(".{fraction:06}") };
    format!("{}T{:02}:{:02}:{:02}{fraction}+00:00", date(day), second / 3600, second / 60 % 60, second % 60)
}

/// Read the clock.
/// Parameters: none.
/// Returns: microseconds since the epoch.
pub fn now_micros() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |elapsed| elapsed.as_micros() as i64)
}

/// Read an ISO time, taking one without a zone as UTC.
/// Parameters: text - time such as `2026-09-21T14:13:20.25+00:00`, or only a date.
/// Returns: microseconds since the epoch, or None for other text.
pub fn parse_iso(text: &str) -> Option<i64> {
    let text = crate::pytext::strip(text);
    let (text, zone) = match text.strip_suffix('Z') {
        Some(rest) => (rest, 0),
        None => match text.get(10..).and_then(|time| time.rfind(['+', '-'])) {
            Some(at) => (&text[..10 + at], zone_seconds(&text[10 + at..])?),
            None => (text, 0),
        },
    };
    let day = days(text.get(..10)?)?;
    let clock = match text.get(10..)? {
        "" => 0,
        rest => clock_micros(rest.get(1..)?)?,
    };
    Some((day * 86_400 - zone) * 1_000_000 + clock)
}

/// Read a zone offset.
/// Parameters: text - offset such as `+02:00`.
/// Returns: seconds east of UTC, or None for other text.
fn zone_seconds(text: &str) -> Option<i64> {
    let size = clock_micros(&text[1..])? / 1_000_000;
    (size < 86_400).then_some(if text.starts_with('-') { -size } else { size })
}

/// Read a time of day.
/// Parameters: text - `HH:MM`, with optional seconds and fraction.
/// Returns: microseconds since midnight, or None for other text.
fn clock_micros(text: &str) -> Option<i64> {
    let (whole, fraction) = text.split_once(['.', ',']).map_or((text, None), |(whole, fraction)| (whole, Some(fraction)));
    let parts = whole.split(':').map(|part| number(part, 2)).collect::<Option<Vec<i64>>>()?;
    let (hour, minute, second) = match parts[..] {
        [hour, minute] if fraction.is_none() => (hour, minute, 0),
        [hour, minute, second] => (hour, minute, second),
        _ => return None,
    };
    let micros = match fraction {
        Some(digits) if !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit()) => format!("{digits:0<6}")[..6].parse().ok()?,
        Some(_) => return None,
        None => 0,
    };
    (hour < 24 && minute < 60 && second < 60).then_some((hour * 3600 + minute * 60 + second) * 1_000_000 + micros)
}

/// Count the days up to a date.
/// Parameters: text - date as YYYY-MM-DD.
/// Returns: days since 1970-01-01, or None when there is no such date.
pub fn days(text: &str) -> Option<i64> {
    let mut parts = text.split('-');
    let (year, month, day) = (number(parts.next()?, 4)?, number(parts.next()?, 2)?, number(parts.next()?, 2)?);
    let shifted_year = if month <= 2 { year - 1 } else { year };
    let (era, month_index) = (shifted_year.div_euclid(400), (month + 9) % 12);
    let year_of_era = shifted_year.rem_euclid(400);
    let count = era * 146_097 + year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + (153 * month_index + 2) / 5 + day - 1 - 719_468;
    (parts.next().is_none() && date(count) == text).then_some(count)
}

/// Read a fixed-width number.
/// Parameters: text - digits; width - required number of digits.
/// Returns: the number, or None for other text.
fn number(text: &str, width: usize) -> Option<i64> {
    (text.len() == width && text.bytes().all(|byte| byte.is_ascii_digit())).then(|| text.parse().ok())?
}

/// Read a time of day in the user's zone.
/// Parameters: seconds - epoch seconds.
/// Returns: the hour and minute.
pub fn local_clock(seconds: f64) -> (i32, i32) {
    let time = seconds.floor() as libc::time_t;
    // SAFETY: both pointers refer to local values, and an all-zero tm is valid.
    let parts = unsafe {
        let mut parts: libc::tm = std::mem::zeroed();
        libc::localtime_r(&time, &mut parts);
        parts
    };
    (parts.tm_hour, parts.tm_min)
}

/// Name the local calendar day of a time.
///
/// Parameters: seconds - epoch seconds.
/// Returns: the date as YYYY-MM-DD.
pub fn local_date(seconds: f64) -> String {
    let time = seconds.floor() as libc::time_t;
    // SAFETY: both pointers refer to local values, and an all-zero tm is valid.
    let parts = unsafe {
        let mut parts: libc::tm = std::mem::zeroed();
        libc::localtime_r(&time, &mut parts);
        parts
    };
    format!("{:04}-{:02}-{:02}", parts.tm_year + 1900, parts.tm_mon + 1, parts.tm_mday)
}

/// Read a clock time without a zone as local time.
///
/// Parameters: seconds - epoch seconds the same clock time has in UTC.
/// Returns: the epoch seconds of that time in the user's zone.
pub fn from_local(seconds: f64) -> f64 {
    let whole = seconds.floor() as libc::time_t;
    // SAFETY: both pointers refer to local values, and an all-zero tm is valid.
    let local = unsafe {
        let mut parts: libc::tm = std::mem::zeroed();
        libc::gmtime_r(&whole, &mut parts);
        parts.tm_isdst = -1;
        libc::mktime(&mut parts)
    };
    local as f64 + (seconds - whole as f64)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Dates match the calendar across leap days and year ends.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn dates_match_calendar() {
        for (days, text) in [(0, "1970-01-01"), (11_016, "2000-02-29"), (19_782, "2024-02-29"), (20_818, "2026-12-31")] {
            assert_eq!(date(days), text);
        }
    }

    /// Times match values printed by Python.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn times_match_python() {
        assert_eq!(iso_time(1_790_000_000.0), "2026-09-21T14:13:20+00:00");
        assert_eq!(iso_time(1_790_000_000.25), "2026-09-21T14:13:20.250000+00:00");
    }

    /// Reading a time inverts writing it, and damaged text is refused.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn iso_times_are_read() {
        for micros in [0, 951_782_400_000_000, 1_790_000_000_250_000, 4_102_444_799_999_999] {
            assert_eq!(parse_iso(&iso_micros(micros)), Some(micros));
        }
        assert_eq!(parse_iso("2026-09-21T16:13:20.25+02:00"), Some(1_790_000_000_250_000));
        assert_eq!(parse_iso("2026-09-21 14:13:20Z"), Some(1_790_000_000_000_000));
        assert_eq!(parse_iso("2026-09-21"), Some(1_789_948_800_000_000));
        for bad in ["", "x", "2026-02-30T00:00:00", "2026-09-21T", "2026-09-21T25:00", "2026-09-21T10:00:00.", "2026-09-21T10:00+", "é026-09-21"] {
            assert_eq!(parse_iso(bad), None, "{bad}");
        }
    }
}
