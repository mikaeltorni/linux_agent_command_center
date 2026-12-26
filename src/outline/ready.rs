//! Remembers which finished terminals still wait to be seen, across restarts.

use super::glow::ReadyGlow;
use crate::window_select::index::state_dir;
use serde_json::{Map, Value, json};
use std::path::PathBuf;

/// Saved glow states by terminal.
pub struct ReadyJournal {
    path: PathBuf,
    records: Map<String, Value>,
}

impl ReadyJournal {
    /// Read the saved states.
    ///
    /// Parameters: path - state file.
    /// Returns: the journal, empty without a usable file.
    pub fn open(path: PathBuf) -> Self {
        let text = std::fs::read_to_string(&path).unwrap_or_default();
        let mut records: Map<String, Value> = serde_json::from_str(&text).unwrap_or_default();
        records.retain(|_, row| row["completion_id"].is_string() && row["unread"].is_boolean());
        Self { path, records }
    }

    /// Read the states of the running helper.
    ///
    /// Parameters: none; reads the environment.
    /// Returns: the journal.
    pub fn standard() -> Self {
        Self::open(state_dir().join("ready-outline-state.json"))
    }

    /// Restore a terminal's glow.
    ///
    /// Parameters: self - journal; note - terminal.
    /// Returns: its state, a new one when it is unknown.
    pub fn restore(&self, note: &str) -> ReadyGlow {
        self.records.get(note).map_or_else(ReadyGlow::default, |row| ReadyGlow {
            seen: row["completion_id"].as_str().unwrap_or_default().into(),
            pending: row["unread"] == true,
            ..ReadyGlow::default()
        })
    }

    /// Save a terminal's glow when it changed.
    ///
    /// Parameters: self - journal; note - terminal; glow - current state.
    /// Returns: None.
    pub fn remember(&mut self, note: &str, glow: &ReadyGlow) {
        let unread = glow.pending || glow.started.is_some();
        let same = |row: &Value| row["completion_id"] == glow.seen.as_str() && row["unread"] == unread;
        if glow.seen.is_empty() || self.records.get(note).is_some_and(same) {
            return;
        }
        self.records.insert(note.into(), json!({ "completion_id": glow.seen, "unread": unread }));
        if let Err(error) = crate::atomic_file::write(&self.path, &Value::Object(self.records.clone()).to_string(), 0o600) {
            eprintln!("WARNING ready state not saved path={}: {error}", self.path.display());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An unread completion survives a restart, and a damaged file is ignored.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn keeps_unread_completions() {
        let path = std::env::temp_dir().join(format!("acc-ready-{}.json", std::process::id()));
        std::fs::write(&path, "broken").expect("file");
        let mut journal = ReadyJournal::open(path.clone());
        journal.remember("a", &ReadyGlow { seen: "t1".into(), pending: true, ..ReadyGlow::default() });
        journal.remember("b", &ReadyGlow::default());
        let saved = ReadyJournal::open(path.clone());
        assert_eq!((saved.restore("a").seen.as_str(), saved.restore("a").pending), ("t1", true));
        assert_eq!(saved.restore("b"), ReadyGlow::default());
        std::fs::remove_file(path).expect("clean");
    }
}
