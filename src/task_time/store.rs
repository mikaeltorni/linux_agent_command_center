//! The timing database. Earlier versions of the program also read and write it.

use super::cohort::{Sample, StageSample, Tags};
use super::{Completed, Labels};
use rusqlite::{params, Connection, OptionalExtension, Row, TransactionBehavior};
use std::path::Path;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const TABLES: &str = "
    CREATE TABLE IF NOT EXISTS samples (
        sample_key TEXT PRIMARY KEY, project TEXT, kind TEXT, model TEXT,
        seconds REAL, units INTEGER, recorded_at REAL, per_task INTEGER);
    CREATE TABLE IF NOT EXISTS observations (
        session TEXT PRIMARY KEY, scope TEXT, last_at REAL, working INTEGER,
        active REAL, step_active REAL, done INTEGER, covered INTEGER);
    CREATE TABLE IF NOT EXISTS forecasts (
        task_key TEXT, done INTEGER, bucket TEXT, project TEXT, kind TEXT,
        model TEXT, effort TEXT, active REAL, raw_seconds REAL,
        unit_rate REAL, actual_seconds REAL, recorded_at REAL,
        PRIMARY KEY(task_key, done));
    CREATE TABLE IF NOT EXISTS stage_samples (
        task_key TEXT, action_index INTEGER, owner TEXT, seconds REAL,
        project TEXT, kind TEXT, model TEXT, effort TEXT, recorded_at REAL,
        verified INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(task_key, action_index));";

/// Columns added after the first release: table, name and type.
const ADDED: [(&str, &str, &str); 14] = [
    ("samples", "effort", "TEXT NOT NULL DEFAULT ''"),
    ("observations", "dimension_key", "TEXT NOT NULL DEFAULT ''"),
    ("observations", "pace_done", "INTEGER NOT NULL DEFAULT -1"),
    ("observations", "pace_active", "REAL NOT NULL DEFAULT 0"),
    ("observations", "stage_layout", "TEXT NOT NULL DEFAULT ''"),
    ("observations", "step_known", "INTEGER NOT NULL DEFAULT 0"),
    ("observations", "work_active", "REAL NOT NULL DEFAULT -1"),
    ("observations", "pace_work_active", "REAL NOT NULL DEFAULT -1"),
    ("observations", "agent_steps", "TEXT NOT NULL DEFAULT ''"),
    ("observations", "structural_layout", "TEXT NOT NULL DEFAULT ''"),
    ("observations", "had_subagents", "INTEGER NOT NULL DEFAULT 0"),
    ("forecasts", "history_kind", "TEXT NOT NULL DEFAULT ''"),
    ("forecasts", "predicted_seconds", "REAL"),
    ("forecasts", "total_steps", "INTEGER"),
];

/// An open timing database.
pub struct Store(Connection);

impl Store {
    /// Open the database, adding whatever an older version lacks.
    ///
    /// Parameters: path - database file; timeout - longest wait for another writer.
    /// Returns: the store, or why it cannot be opened.
    pub fn open(path: &Path, timeout: Duration) -> rusqlite::Result<Self> {
        if let Some(folder) = path.parent() {
            // Opening reports the problem when this fails.
            let _ = std::fs::create_dir_all(folder);
        }
        let db = Connection::open(path)?;
        db.busy_timeout(timeout)?;
        db.query_row("PRAGMA journal_mode=WAL", [], |_| Ok(()))?;
        // A power cut may lose the last seconds of timing but not damage the file.
        db.execute_batch("PRAGMA synchronous=NORMAL")?;
        db.execute_batch(TABLES)?;
        for (table, column, kind) in ADDED {
            if !has_column(&db, table, column)? {
                let added = db.execute_batch(&format!("ALTER TABLE {table} ADD COLUMN {column} {kind}"));
                // Another process may have added it first.
                if added.is_err() && !has_column(&db, table, column)? {
                    added?;
                }
            }
        }
        Ok(Self(db))
    }

    /// Give access for statements that stand alone.
    ///
    /// Parameters: self - store.
    /// Returns: the connection.
    pub fn reader(&self) -> &Connection {
        &self.0
    }

    /// Make several changes that are saved together or not at all.
    ///
    /// Parameters: self - store; change - work inside the transaction.
    /// Returns: the result of the work, or the first error.
    pub fn write<T>(&mut self, change: impl FnOnce(&Connection) -> rusqlite::Result<T>) -> rusqlite::Result<T> {
        let transaction = self.0.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let result = change(&transaction)?;
        transaction.commit()?;
        Ok(result)
    }
}

/// Look for a column.
///
/// Parameters: db - database; table - table name; column - column name.
/// Returns: whether the table has it.
fn has_column(db: &Connection, table: &str, column: &str) -> rusqlite::Result<bool> {
    db.query_row("SELECT count(*) FROM pragma_table_info(?) WHERE name=?", [table, column], |row| row.get(0))
}

/// Read the clock.
///
/// Parameters: none.
/// Returns: seconds since the epoch.
pub fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |elapsed| elapsed.as_secs_f64())
}

/// Read the labels of a measurement.
///
/// Parameters: row - row that selects all four label columns.
/// Returns: the labels.
pub fn tags(row: &Row) -> rusqlite::Result<Tags> {
    Ok(Tags { project: row.get("project")?, kind: row.get("kind")?, model: row.get("model")?, effort: row.get("effort")? })
}

/// Read the finished tasks with matching labels among the newest 2,000.
///
/// Parameters: db - database; labels - current task; the project may differ.
/// Returns: the tasks, newest first.
pub fn samples(db: &Connection, labels: &Labels) -> rusqlite::Result<Vec<Sample>> {
    db.prepare("SELECT * FROM (SELECT * FROM samples ORDER BY recorded_at DESC LIMIT 2000)
                WHERE effort=?1 AND ?2 IN ('', model) AND ?3 IN ('', kind)")?
        .query_map([&labels.effort, &labels.model, &labels.kind], |row| Ok(Sample {
        tags: tags(row)?,
        seconds: row.get("seconds")?,
        units: row.get("units")?,
        per_task: row.get::<_, Option<i64>>("per_task")?.unwrap_or(0) != 0,
    }))?.collect()
}

/// Read the actions of finished tasks with matching labels among the newest 2,000.
///
/// Parameters: db - database; labels - current task; the project may differ.
/// Returns: the actions, newest first.
pub fn stage_samples(db: &Connection, labels: &Labels) -> rusqlite::Result<Vec<StageSample>> {
    db.prepare("SELECT * FROM (SELECT * FROM stage_samples WHERE verified=1 ORDER BY recorded_at DESC LIMIT 2000)
                WHERE effort=?1 AND ?2 IN ('', model) AND ?3 IN ('', kind)")?
        .query_map([&labels.effort, &labels.model, &labels.kind], |row| Ok(StageSample {
            tags: tags(row)?, task: row.get("task_key")?, owner: row.get("owner")?, seconds: row.get("seconds")?,
        }))?.collect()
}

/// Add a finished task once and keep the newest 2,000.
///
/// Parameters: db - database; sample - checked measurement.
/// Returns: whether it was new.
pub fn record(db: &Connection, sample: &Completed) -> rusqlite::Result<bool> {
    let labels = &sample.labels;
    let added = db.execute(
        "INSERT OR IGNORE INTO samples (sample_key, project, kind, model, seconds, units, recorded_at, per_task, effort)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        params![sample.key, labels.project, labels.kind, labels.model, sample.seconds, sample.units, now(),
                sample.per_task, labels.effort])?;
    db.execute("DELETE FROM samples WHERE sample_key NOT IN
                (SELECT sample_key FROM samples ORDER BY recorded_at DESC LIMIT 2000)", [])?;
    Ok(added > 0)
}

/// Read the effort of a finished task.
///
/// Parameters: db - database; key - task identity.
/// Returns: the effort, empty when unknown, or None for a task without a sample.
pub fn effort(db: &Connection, key: &str) -> rusqlite::Result<Option<String>> {
    db.query_row("SELECT effort FROM samples WHERE sample_key=?", [key], |row| row.get(0)).optional()
}

/// Correct the labels of a finished task.
///
/// Parameters: db - database; key - task identity; model - model; effort - effort.
/// Returns: the number of changed rows.
pub fn relabel(db: &Connection, key: &str, model: &str, effort: &str) -> rusqlite::Result<usize> {
    db.execute("UPDATE samples SET model=?, effort=? WHERE sample_key=?", [model, effort, key])
}

/// List the models of actions that were saved without an effort.
///
/// Parameters: db - database; kind - harness.
/// Returns: the recorded model names.
pub fn unlabelled(db: &Connection, kind: &str) -> rusqlite::Result<Vec<String>> {
    db.prepare("SELECT DISTINCT model FROM stage_samples WHERE kind=? AND effort='' AND model IS NOT NULL")?
        .query_map([kind], |row| row.get(0))?.collect()
}

/// Add the effort to actions that were saved without one.
///
/// Parameters: db - database; kind - harness; model - recorded model; effort - effort.
/// Returns: the number of changed rows.
pub fn label_stages(db: &Connection, kind: &str, model: &str, effort: &str) -> rusqlite::Result<usize> {
    db.execute("UPDATE stage_samples SET effort=? WHERE kind=? AND model=? AND effort=''", [effort, kind, model])
}
