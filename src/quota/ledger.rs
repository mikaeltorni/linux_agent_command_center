//! Times of the last probes, shared by every program that starts one.

use crate::state::store;
use crate::tracker::Object;
use crate::pyjson;
use serde_json::Value;
use std::fs::File;
use std::io;
use std::path::{Path, PathBuf};

/// Seconds between two probes of one account or model.
const PAUSE: f64 = 600.0;

/// The attempts of one kind of probe, locked while the value lives.
pub struct Ledger {
    path: PathBuf,
    attempts: Object,
    _lock: File,
}

impl Ledger {
    /// Lock and read a ledger. A damaged one is an error, so that nothing is probed twice.
    /// Parameters: root - tracker state directory; name - file name without its suffix.
    /// Returns: the ledger, or a file error.
    pub fn open(root: &Path, name: &str) -> io::Result<Ledger> {
        let lock = store::lock(&root.join(format!("{name}.lock")))?;
        let path = root.join(format!("{name}.json"));
        let attempts = store::read(&path)?;
        Ok(Ledger { path, attempts, _lock: lock })
    }

    /// Tell whether the pause since the last attempt is over.
    /// Parameters: key - account or model; now - epoch seconds.
    /// Returns: true when a probe may start; an unreadable time counts as recent.
    pub fn is_due(&self, key: &str, now: f64) -> bool {
        self.attempts.get(key).map_or(Some(0.0), Value::as_f64).is_some_and(|last| now - last >= PAUSE)
    }

    /// Save an attempt before it starts.
    /// Parameters: key - account or model; now - epoch seconds.
    /// Returns: nothing, or a file error.
    pub fn record(&mut self, key: &str, now: f64) -> io::Result<()> {
        eprintln!("Ledger::record key={key} now={now}");
        self.attempts.insert(key.into(), now.into());
        store::replace(&self.path, &self.path.with_extension("tmp"), &pyjson::dumps(&Value::Object(self.attempts.clone()), None, true))
    }
}
