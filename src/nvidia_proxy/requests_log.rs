//! Daily request counts, read by the agentic-cli-status poller.
//!
//! NVIDIA offers no usage endpoint, so the proxy counts every Codex turn in
//! `$XDG_STATE_HOME/nvidia-responses-proxy/requests.json`, one week deep.

use crate::clock::date;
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
