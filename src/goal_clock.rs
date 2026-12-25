//! Read whether a session pursues a goal, and since when.
//!
//! Codex counts the seconds spent on a goal in its database. Grok saves when
//! the goal was made.

use crate::clock::{iso_micros, parse_iso};
use rusqlite::types::ValueRef;
use rusqlite::{Connection, OpenFlags, OptionalExtension};
use serde::Deserialize;
use serde_json::Value;
use std::path::Path;
use std::time::Duration;

/// Longest wait for a database that Codex is writing.
const BUSY_WAIT: Duration = Duration::from_millis(100);
/// Microseconds in one second.
const SECOND: i64 = 1_000_000;

/// Session whose goal is read.
#[derive(Debug, Deserialize)]
pub struct Query {
    /// The session runs Grok, not Codex.
    pub grok: bool,
    /// Data folder of the CLI's account.
    pub home: String,
    /// Session ID of the CLI.
    pub thread: String,
    /// Observation time.
    pub now: Option<String>,
    /// Start of the current turn.
    pub task_started: Option<String>,
    /// Start of the terminal.
    pub session_started: Option<String>,
}

/// Read the goal of one session.
///
/// Parameters: query - session and the times known about it.
/// Returns: whether a goal is active, and its start when known.
pub fn read(query: &Query) -> (bool, Option<String>) {
    if query.thread.is_empty() || query.home.is_empty() {
        return (false, None);
    }
    let home = Path::new(&query.home);
    if query.grok { grok(home, &query.thread) } else { codex(home, query).unwrap_or((false, None)) }
}

/// Read Grok's goal file of one session.
///
/// Parameters: home - Grok's data folder; thread - session ID.
/// Returns: whether the goal is active, and when it was made.
fn grok(home: &Path, thread: &str) -> (bool, Option<String>) {
    // A folder in the ID would read another session's goal.
    if thread.contains('/') || thread == "." || thread == ".." {
        return (false, None);
    }
    // The folder of a project can change, so every project is searched.
    let projects = std::fs::read_dir(home.join("sessions")).into_iter().flatten().flatten();
    let file = projects
        .map(|project| project.path().join(thread).join("goal/state.json"))
        .find(|file| file.is_file());
    let state: Value = file
        .and_then(|file| std::fs::read(file).ok())
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default();
    if state["status"] != "active" {
        return (false, None);
    }
    (true, state["created_at"].as_str().and_then(parse_iso).map(iso_micros))
}

/// Read Codex's goal of one session.
///
/// Parameters: home - Codex's data folder; query - session and known times.
/// Returns: whether the goal is active and its start, or an error of the database.
fn codex(home: &Path, query: &Query) -> rusqlite::Result<(bool, Option<String>)> {
    let database = home.join("goals_1.sqlite");
    if !database.is_file() {
        return Ok((false, None));
    }
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let database = Connection::open_with_flags(database, flags)?;
    database.busy_timeout(BUSY_WAIT)?;
    // Older versions of Codex do not count the time.
    let counted: i64 = database.query_row(
        "SELECT count(*) FROM pragma_table_info('thread_goals') \
         WHERE name IN ('time_used_seconds', 'updated_at_ms')",
        [],
        |row| row.get(0),
    )?;
    let clock = if counted == 2 { "time_used_seconds, updated_at_ms" } else { "NULL, NULL" };
    let goal = database
        .query_row(
            &format!("SELECT status, {clock} FROM thread_goals WHERE thread_id = ?"),
            [&query.thread],
            |row| {
                let active = matches!(row.get_ref(0)?, ValueRef::Text(b"active"));
                Ok((active, integer(row.get_ref(1)?), integer(row.get_ref(2)?)))
            },
        )
        .optional()?;
    let Some((true, used, updated)) = goal else { return Ok((false, None)) };
    Ok((true, started(query, used, updated).map(iso_micros)))
}

/// Work out when a goal with this much counted time would have started.
///
/// Codex adds time only at intervals, so the time since the last count is added.
///
/// Parameters: query - known times; used - counted seconds; updated - epoch
///     milliseconds of the last count.
/// Returns: epoch microseconds, or None without the needed times.
fn started(query: &Query, used: Option<i64>, updated: Option<i64>) -> Option<i64> {
    let time = |text: &Option<String>| text.as_deref().and_then(parse_iso);
    let (now, task) = (time(&query.now)?, time(&query.task_started)?);
    let counted = updated?.checked_mul(1000)?;
    let baseline = counted.max(task).max(time(&query.session_started).unwrap_or(i64::MIN));
    let elapsed = used?.max(0).checked_mul(SECOND)?.checked_add((now - baseline).max(0))?;
    // Python has no dates before the year 1.
    now.checked_sub(elapsed).filter(|start| *start >= -62_135_596_800 * SECOND)
}

/// Read a whole number.
///
/// Parameters: value - database value.
/// Returns: the number without a fraction, or None for other types.
fn integer(value: ValueRef) -> Option<i64> {
    match value {
        ValueRef::Integer(number) => Some(number),
        ValueRef::Real(number) => Some(number as i64),
        _ => None,
    }
}
