//! Tracker CLI operations for saved Codex accounts.

use super::Tracker;
use crate::codex_accounts::registry;
use crate::pytext;
use serde_json::Value;

/// Persist the account used by later plain Codex launches.
/// Parameters: tracker - files and log; id - requested account number.
/// Returns: zero after selection, or 2 when the registry refuses it.
pub fn select(tracker: &Tracker, id: i64) -> u8 {
    eprintln!("tracker=<redacted> id={id}");
    let status = match registry::select(&tracker.root, id) {
        Ok(row) => {
            let home = row.get("home").and_then(Value::as_str).unwrap_or_default();
            let label = row.get("label").and_then(Value::as_str).map(pytext::strip).unwrap_or_default();
            let suffix = if label.is_empty() { String::new() } else { format!(" label={label}") };
            println!("selected Codex instance {id} home={home}{suffix}");
            tracker.log.add(&format!("codex-select id={id} home={home}"));
            0
        }
        Err(error) => {
            eprintln!("acc: {error}");
            2
        }
    };
    eprintln!("result={status}");
    status
}
