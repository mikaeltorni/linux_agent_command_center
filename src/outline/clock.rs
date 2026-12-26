//! Corrects a work clock from the record that Antigravity keeps of its own turns.

use super::label::{Age, Mode};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::Path;

const RUN_COLOR: [u8; 3] = [0xE6, 0xC2, 0x00];
const IDLE_COLOR: [u8; 3] = [0x7D, 0x82, 0x8C];

/// Last read launch record, kept until its file changes.
#[derive(Default)]
pub struct LaunchClock {
    file: Option<(u64, i64, i64)>,
    state: String,
    start: i64,
    end: i64,
}

impl LaunchClock {
    /// Correct a published clock.
    ///
    /// Parameters: self - cache of one terminal; folder - Antigravity state; age - published clock.
    /// Returns: the corrected clock, or the same one without a newer record.
    pub fn refresh(&mut self, folder: &Path, age: &Age) -> Age {
        if age.launch.is_empty() || !self.load(folder, &age.launch) {
            return age.clone();
        }
        let running = age.mode == Mode::Run;
        let corrected = |mode, since, color| Age { mode, since, color, estimate: String::new(), ..age.clone() };
        if ["working", "tool_use"].contains(&self.state.as_str()) && self.start != 0 && (!running || self.start > age.native_start) {
            corrected(Mode::Run, self.start, RUN_COLOR)
        } else if self.end != 0 && (running || self.end > age.since) {
            let mode = if running { Mode::Ago } else { age.mode };
            corrected(mode, self.end, if running { IDLE_COLOR } else { age.color })
        } else {
            age.clone()
        }
    }

    /// Read the launch record when its file changed.
    ///
    /// Parameters: self - cache; folder - Antigravity state; launch - launch token.
    /// Returns: false when there is no record.
    fn load(&mut self, folder: &Path, launch: &str) -> bool {
        let digest = Sha256::digest(launch.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect::<String>();
        let path = folder.join(digest).with_extension("launch");
        let Ok(info) = fs::metadata(&path) else { return false };
        let file = Some((info.ino(), info.mtime(), info.mtime_nsec()));
        if self.file == file {
            return true;
        }
        let row: Value = fs::read_to_string(&path).ok().and_then(|text| serde_json::from_str(&text).ok()).unwrap_or_default();
        self.state = row["state"].as_str().unwrap_or_default().to_string();
        (self.start, self.end) = (epoch(&row["started_at"]), epoch(&row["completed_at"]));
        if ["idle", "error"].contains(&self.state.as_str()) {
            let conversation = row["conversation"].as_str().filter(|name| !name.contains(['/', '.']));
            let journal = conversation.and_then(|name| fs::read_to_string(folder.join(format!("{name}.jsonl"))).ok());
            if let Some((start, end)) = journal.and_then(|text| finished_turn(&text, launch)) {
                (self.start, self.end) = (start, end);
            }
        }
        self.file = file;
        true
    }
}

/// Read a stored time.
///
/// Parameters: value - ISO text or Unix seconds.
/// Returns: Unix seconds, 0 when missing or unusable.
fn epoch(value: &Value) -> i64 {
    match value {
        Value::Number(number) => number.as_f64().map_or(0, |seconds| seconds.max(0.0) as i64),
        Value::String(text) => crate::clock::parse_iso(text.trim()).map_or(0, |micros| micros.div_euclid(1_000_000)),
        _ => 0,
    }
}

/// Find the last finished turn of a launch.
///
/// Parameters: journal - one JSON row per line; launch - launch token.
/// Returns: its start and end, or nothing.
fn finished_turn(journal: &str, launch: &str) -> Option<(i64, i64)> {
    let (mut result, mut previous) = (None, Map::new());
    let has = |row: &Map<String, Value>, name| row.get(name).is_some_and(|value| ![Value::Null, "".into(), false.into(), 0.into()].contains(value));
    for line in journal.lines() {
        let row = match serde_json::from_str(line) {
            Ok(Value::Object(row)) if row.get("launch").and_then(Value::as_str) == Some(launch) => row,
            _ => {
                previous.clear();
                continue;
            }
        };
        let state = row.get("state").and_then(Value::as_str).unwrap_or_default();
        if has(&row, "turn") {
            result = None;
        } else if has(&previous, "turn") && ["idle", "error"].contains(&state) {
            let start = if has(&previous, "started_at") { &previous["started_at"] } else { previous.get("at").unwrap_or(&Value::Null) };
            result = Some((epoch(start), epoch(row.get("at").unwrap_or(&Value::Null))));
        }
        previous = row;
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A turn ends at its idle row; a newer open turn hides it.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_finished_turns() {
        let done = "{\"launch\":\"a\",\"turn\":\"1\",\"at\":10,\"state\":\"working\"}\n{\"launch\":\"a\",\"at\":25.5,\"state\":\"idle\"}\n";
        assert_eq!(finished_turn(done, "a"), Some((10, 25)));
        assert_eq!(finished_turn(done, "b"), None);
        assert_eq!(finished_turn(&format!("{done}{{\"launch\":\"a\",\"turn\":\"2\",\"at\":30}}"), "a"), None);
    }

    /// The record starts a stopped clock and stops a running one.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn corrects_the_clock() {
        let age = |mode, since| Age {
            since, color: [1; 3], mode, behind: 0, unpushed: 0, estimate: "x".into(), launch: "none".into(), native_start: 50,
        };
        let folder = std::env::temp_dir().join(format!("acc-clock-{}", std::process::id()));
        fs::create_dir_all(&folder).expect("folder");
        let name: String = Sha256::digest(b"none").iter().map(|byte| format!("{byte:02x}")).collect();
        let write = |text: &str| fs::write(folder.join(&name).with_extension("launch"), text).expect("record");
        let mut clock = LaunchClock::default();
        assert_eq!(clock.refresh(&folder, &age(Mode::Ago, 1)), age(Mode::Ago, 1));
        write("{\"state\":\"working\",\"started_at\":\"1970-01-01T00:01:40+00:00\"}");
        let started = clock.refresh(&folder, &age(Mode::Ago, 1));
        assert_eq!((started.mode, started.since, started.color, started.estimate.as_str()), (Mode::Run, 100, RUN_COLOR, ""));
        write("{\"state\":\"idle\",\"completed_at\":170}");
        let stopped = clock.refresh(&folder, &age(Mode::Run, 100));
        assert_eq!((stopped.mode, stopped.since, stopped.color), (Mode::Ago, 170, IDLE_COLOR));
        assert_eq!(clock.refresh(&folder, &age(Mode::Ago, 200)), age(Mode::Ago, 200));
        fs::remove_dir_all(&folder).expect("clean");
    }
}
