//! Daily request counts, read by the agentic-cli-status poller.
//!
//! NVIDIA offers no usage endpoint, so the proxy counts every Codex turn in
//! `$XDG_STATE_HOME/nvidia-responses-proxy/requests.json`, one week deep.

use crate::{atomic_file, pyjson};
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};
use std::sync::Mutex;

const KEEP_DAYS: i64 = 7;

/// A counter file shared by all connection threads.
pub struct RequestsLog {
    path: PathBuf,
    lock: Mutex<()>,
}

/// Format the UTC date of a day number.
/// Parameters: days - days since 1970-01-01.
/// Returns: the date as YYYY-MM-DD.
fn date(days: i64) -> String {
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

impl RequestsLog {
    /// Select the counter file.
    /// Parameters: state_home - XDG state directory.
    /// Returns: a counter that has not touched the disk.
    pub fn new(state_home: &Path) -> Self {
        eprintln!("RequestsLog::new state_home={}", state_home.display());
        RequestsLog { path: state_home.join("nvidia-responses-proxy/requests.json"), lock: Mutex::new(()) }
    }

    /// Count one request and drop days older than a week.
    /// Parameters: unix_seconds - current time.
    /// Returns: None; a failed count never blocks the request.
    pub fn record(&self, unix_seconds: u64) {
        eprintln!("RequestsLog::record unix_seconds={unix_seconds}");
        let _guard = self.lock.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let mut days: Map<String, Value> =
            std::fs::read_to_string(&self.path).ok().and_then(|text| serde_json::from_str(&text).ok()).unwrap_or_default();
        let today = (unix_seconds / 86_400) as i64;
        let count = days.get(&date(today)).and_then(Value::as_u64).unwrap_or(0) + 1;
        days.insert(date(today), json!(count));
        let cutoff = date(today - KEEP_DAYS);
        days.retain(|day, _| *day >= cutoff);
        let text = pyjson::dumps(&Value::Object(days), Some(2), true) + "\n";
        if let Err(error) = atomic_file::write(&self.path, &text, 0o644) {
            eprintln!("RequestsLog::record failed: {error}");
        }
    }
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

    /// Counts add up, old days leave, and a corrupt file starts over.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn counts_and_prunes() {
        let home = std::env::temp_dir().join(format!("acc-requests-{}", std::process::id()));
        let log = RequestsLog::new(&home);
        std::fs::create_dir_all(log.path.parent().unwrap()).unwrap();
        std::fs::write(&log.path, r#"{"1970-01-01": 4, "1970-01-04": 2}"#).unwrap();
        log.record(9 * 86_400);
        log.record(9 * 86_400 + 5);
        assert_eq!(std::fs::read_to_string(&log.path).unwrap(), "{\n  \"1970-01-04\": 2,\n  \"1970-01-10\": 2\n}\n");
        std::fs::write(&log.path, "not json").unwrap();
        log.record(0);
        assert_eq!(std::fs::read_to_string(&log.path).unwrap(), "{\n  \"1970-01-01\": 1\n}\n");
        std::fs::remove_dir_all(home).unwrap();
    }
}
