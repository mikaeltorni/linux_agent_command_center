//! Dates without a time library.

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
    let micros = seconds.trunc() as i64 * 1_000_000 + (seconds.fract() * 1e6).round_ties_even() as i64;
    let (total, fraction) = (micros.div_euclid(1_000_000), micros.rem_euclid(1_000_000));
    let (day, second) = (total.div_euclid(86_400), total.rem_euclid(86_400));
    let fraction = if fraction == 0 { String::new() } else { format!(".{fraction:06}") };
    format!("{}T{:02}:{:02}:{:02}{fraction}+00:00", date(day), second / 3600, second / 60 % 60, second % 60)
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
}
