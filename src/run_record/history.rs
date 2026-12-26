//! Durable record of when each terminal's agent last worked.
//!
//! The tracker's agent records end with the agent process. This file outlives a reboot, because its
//! keys are the ACC terminal names that a restored session uses again.

use crate::clock::{iso_micros, parse_iso};
use crate::{atomic_file, pyjson};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

/// Microseconds in one second.
const SECOND: i64 = 1_000_000;
/// Longest time a continuing run stays only in memory. A start or an end is written at once.
const FLUSH_INTERVAL: i64 = 60 * SECOND;
/// Age at which an idle terminal is dropped.
const RETENTION: i64 = 30 * 86_400 * SECOND;

/// Work times of one terminal, in epoch microseconds.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Record {
    /// Start of the run in flight.
    pub working_since: Option<i64>,
    /// Last time the agent worked.
    pub last_worked_at: Option<i64>,
}

/// What one status pass saw of a terminal.
#[derive(Clone, Copy, Debug, Default)]
pub struct Sample {
    /// The agent works now.
    pub working: bool,
    /// Recorded start of the turn.
    pub started: Option<i64>,
    /// Recorded end of the turn.
    pub ended: Option<i64>,
    /// The start comes from a proven console counter and replaces a provisional one.
    pub correct_start: bool,
}

/// The records of one file, kept in memory between passes.
#[derive(Debug, Default)]
pub struct History {
    path: PathBuf,
    records: BTreeMap<String, Record>,
    dirty: bool,
    urgent: bool,
    last_flush: Option<i64>,
    modified: Option<SystemTime>,
}

impl History {
    /// Read a history file. A missing or damaged file gives an empty history.
    ///
    /// Parameters: path - history file; events - messages for the caller's log.
    /// Returns: the history.
    pub fn load(path: &Path, events: &mut Vec<(String, String)>) -> Self {
        let mut history = Self { path: path.to_path_buf(), ..Self::default() };
        let text = match std::fs::read(path) {
            Ok(text) => text,
            Err(error) => {
                if error.kind() != std::io::ErrorKind::NotFound {
                    events.push(("warning".into(), format!("unreadable work history path={}: {error}", path.display())));
                }
                return history;
            }
        };
        history.modified = modified(path);
        let document: Value = serde_json::from_slice(&text).unwrap_or_else(|error| {
            events.push(("warning".into(), format!("unreadable work history path={}: {error}", path.display())));
            Value::Null
        });
        for (name, row) in document["sessions"].as_object().into_iter().flatten() {
            if name.trim().is_empty() || !row.is_object() {
                continue;
            }
            let time = |key: &str| row[key].as_str().and_then(parse_iso);
            let record = Record { working_since: time("working_since"), last_worked_at: time("last_worked_at") };
            history.records.insert(name.trim().to_string(), record);
        }
        history
    }

    /// Tell whether the file still holds what this history last read or wrote.
    ///
    /// Parameters: none.
    /// Returns: false after another process rewrote or removed the file.
    pub fn is_current(&self) -> bool {
        modified(&self.path) == self.modified
    }

    /// Look up one terminal.
    ///
    /// Parameters: name - terminal name.
    /// Returns: its record, empty for an unknown terminal.
    pub fn get(&self, name: &str) -> Record {
        self.records.get(name).copied().unwrap_or_default()
    }

    /// Add one pass's sample of a terminal.
    ///
    /// Parameters: name - terminal name; sample - what the pass saw; now - time of the pass.
    /// Returns: the updated record.
    pub fn observe(&mut self, name: &str, sample: Sample, now: i64) -> Record {
        let previous = self.get(name);
        let mut record = previous;
        let mut urgent = false;
        // The end hook is the authoritative time at which the agent stopped.
        if sample.ended > record.last_worked_at {
            record.last_worked_at = sample.ended;
            urgent = true;
        }
        match (sample.working, record.working_since) {
            (true, None) => {
                record.working_since = sample.started.or(Some(now));
                urgent = true;
            }
            (true, Some(since)) => {
                // A new turn can begin without an idle pass between the two.
                if let Some(started) = sample.started.filter(|at| *at > since || sample.correct_start && *at != since) {
                    record.working_since = Some(started);
                    urgent = true;
                }
            }
            (false, Some(_)) => {
                record.last_worked_at = record.last_worked_at.max(sample.ended.or(Some(now)));
                record.working_since = None;
                urgent = true;
            }
            (false, None) => {}
        }
        if sample.working {
            record.last_worked_at = record.last_worked_at.max(Some(now));
        }
        if record != previous {
            self.records.insert(name.to_string(), record);
            self.dirty = true;
            self.urgent |= urgent;
        }
        record
    }

    /// Write the file when it changed and a write is due.
    ///
    /// Parameters: now - time of the pass; events - messages for the caller's log.
    /// Returns: whether the file was written.
    pub fn flush(&mut self, now: i64, events: &mut Vec<(String, String)>) -> bool {
        let waiting = !self.urgent && self.last_flush.is_some_and(|last| now - last < FLUSH_INTERVAL);
        if !self.dirty || waiting {
            return false;
        }
        self.records.retain(|_, record| {
            record.working_since.is_some() || record.last_worked_at.is_some_and(|at| at >= now - RETENTION)
        });
        let text = |time: Option<i64>| time.map(iso_micros).unwrap_or_default();
        let sessions: Map<String, Value> = self.records.iter().map(|(name, record)| {
            // Keys are in alphabetical order, as in files written before.
            (name.clone(), json!({"last_worked_at": text(record.last_worked_at), "working_since": text(record.working_since)}))
        }).collect();
        let document = pyjson::dumps(&json!({"sessions": sessions}), Some(2), true) + "\n";
        if let Err(error) = atomic_file::write(&self.path, &document, 0o644) {
            // The label falls back to the file age; a failed write must not stop the pass.
            events.push(("warning".into(), format!("work-history write failed path={}: {error}", self.path.display())));
            return false;
        }
        self.dirty = false;
        self.urgent = false;
        self.last_flush = Some(now);
        self.modified = modified(&self.path);
        true
    }
}

/// Read a file's modification time.
///
/// Parameters: path - file.
/// Returns: the time, or None for a file that cannot be read.
fn modified(path: &Path) -> Option<SystemTime> {
    std::fs::metadata(path).and_then(|data| data.modified()).ok()
}
