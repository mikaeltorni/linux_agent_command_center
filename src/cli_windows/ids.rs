//! Gives each agent window a number that is never used again.

use super::{Row, identity, in_progress, integer, read_json, text};
use rusqlite::{Connection, OptionalExtension, TransactionBehavior, params};
use serde_json::{Value, json};
use std::path::{Path, PathBuf};
use std::time::Duration;

const LEDGER_WAIT: Duration = Duration::from_secs(30);
const LAST: i64 = 1_000_000_000;

/// Locate the published numbers.
///
/// Parameters: folder - state folder.
/// Returns: the file path.
pub fn path(folder: &Path) -> PathBuf {
    folder.join("cli_window_ids.json")
}

/// Number every identifiable window in desktop order.
///
/// Parameters: windows - live windows; folder - state folder.
/// Returns: the windows with identity, progress and number, or a ledger error.
pub fn assign(windows: Vec<Row>, folder: &Path) -> rusqlite::Result<Vec<Row>> {
    let mut rows: Vec<Row> = windows
        .into_iter()
        .filter_map(|mut row| {
            let name = Some(identity(&row)).filter(|name| !name.is_empty())?;
            let working = in_progress(&row);
            row.insert("instance_id".into(), name.into());
            row.insert("in_progress".into(), working.into());
            Some(row)
        })
        .collect();
    rows.sort_by_key(|row| {
        let place = |name, missing| integer(row.get(name)).unwrap_or(missing);
        (place("desktop", LAST), place("y", 0), place("x", 0))
    });
    if !rows.is_empty() {
        allocate(&mut rows, folder)?;
    }
    Ok(rows)
}

/// Look up or reserve the numbers in one exclusive transaction.
///
/// Parameters: rows - identified windows, changed in place; folder - state folder.
/// Returns: nothing, or a ledger error. A damaged ledger is never rebuilt.
fn allocate(rows: &mut [Row], folder: &Path) -> rusqlite::Result<()> {
    let _ = std::fs::create_dir_all(folder);
    let mut database = Connection::open(folder.join("cli_window_id_ledger.sqlite3"))?;
    database.busy_timeout(LEDGER_WAIT)?;
    let ledger = database.transaction_with_behavior(TransactionBehavior::Immediate)?;
    ledger.execute(
        "CREATE TABLE IF NOT EXISTS ids (instance_id TEXT PRIMARY KEY, \
         display_id INTEGER UNIQUE NOT NULL CHECK(display_id >= 0))",
        [],
    )?;
    if ledger.query_row("SELECT 1 FROM ids LIMIT 1", [], |_| Ok(())).optional()?.is_none() {
        for row in published(folder) {
            let number = row.get("display_id").and_then(Value::as_i64).filter(|number| *number >= 0);
            let name = Some(identity(&row)).filter(|name| !name.is_empty());
            if let (Some(number), Some(name)) = (number, name) {
                ledger.execute("INSERT OR IGNORE INTO ids VALUES (?, ?)", params![name, number])?;
            }
        }
    }
    let mut next: i64 =
        ledger.query_row("SELECT COALESCE(MAX(display_id), -1) + 1 FROM ids", [], |row| row.get(0))?;
    for row in rows {
        let name = text(row, "instance_id");
        let known = ledger
            .query_row("SELECT display_id FROM ids WHERE instance_id = ?", [&name], |row| row.get(0))
            .optional()?;
        let number = known.unwrap_or(next);
        if known.is_none() {
            ledger.execute("INSERT INTO ids VALUES (?, ?)", params![name, number])?;
            next += 1;
        }
        row.insert("display_id".into(), number.into());
    }
    ledger.commit()
}

/// Read the published windows.
///
/// Parameters: folder - state folder.
/// Returns: the windows, none when the file is missing or damaged.
pub fn published(folder: &Path) -> Vec<Row> {
    let Value::Array(rows) = read_json(&path(folder))["windows"].take() else {
        return Vec::new();
    };
    rows.into_iter()
        .filter_map(|row| match row {
            Value::Object(row) => Some(row),
            _ => None,
        })
        .collect()
}

/// Publish the numbers for terminals and other programs.
///
/// Parameters: windows - numbered windows; target - file to replace.
/// Returns: nothing, or why the file could not be written.
pub fn publish(windows: &[Row], target: &Path) -> std::io::Result<()> {
    let rows: Vec<Value> = windows
        .iter()
        .map(|row| {
            let name = text(row, "instance_id");
            let note = Some(text(row, "note_id")).filter(|note| !note.is_empty());
            let mut shown = json!({
                "instance_id": name,
                "display_id": integer(row.get("display_id")).unwrap_or(0),
                "note_id": note.unwrap_or_else(|| name.clone()),
                "desktop": row.get("desktop"),
                "x": row.get("x"),
                "y": row.get("y"),
            });
            if row.get("in_progress").is_some_and(|flag| !flag.is_null()) {
                shown["in_progress"] = in_progress(row).into();
            }
            shown
        })
        .collect();
    crate::atomic_file::write(target, &json!({ "windows": rows }).to_string(), 0o600)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Read rows from JSON.
    ///
    /// Parameters: value - array of objects.
    /// Returns: the rows.
    fn rows(value: Value) -> Vec<Row> {
        serde_json::from_value(value).expect("rows")
    }

    /// Windows are ordered by desktop and place, and unnamed ones are skipped.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn numbers_follow_the_desktop() {
        let folder = std::env::temp_dir().join(format!("acc-ids-{}", std::process::id()));
        let found = assign(
            rows(json!([
                {"note_id": "far", "desktop": 1}, {"note_id": " "},
                {"note_id": "right", "desktop": 0, "x": 9, "phase": "DONE"},
                {"tmux_name": "left", "desktop": 0, "x": 1}, {"key": "unplaced"}
            ])),
            &folder,
        );
        std::fs::remove_dir_all(&folder).expect("remove");
        let found: Vec<_> = found
            .expect("ledger")
            .iter()
            .map(|row| (text(row, "instance_id"), integer(row.get("display_id")), in_progress(row)))
            .collect();
        let expected = [("left", 0, true), ("right", 1, false), ("far", 2, true), ("unplaced", 3, true)];
        assert_eq!(found, expected.map(|(name, number, working)| (name.into(), Some(number), working)));
    }
}
