//! Read what OpenCode's database says about one session.
//!
//! OpenCode may be writing, so every read is short and gives up when locked.
//! An unreadable database counts as no evidence.

use crate::opencode_free::{open, resume::refusal};
use crate::pytext;
use rusqlite::types::Value as Cell;
use rusqlite::{Result, Row, params_from_iter};
use serde::Deserialize;
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Longest wait for a lock in a status check.
const STATUS_WAIT: Duration = Duration::from_millis(50);
/// Longest wait for a lock when a session is looked up for a restore.
const LOOKUP_WAIT: Duration = Duration::from_secs(1);

/// Rules for finding the conversation of a project.
#[derive(Debug, Deserialize)]
pub struct Search {
    /// OpenCode's database.
    path: PathBuf,
    /// Resolved project folder.
    directory: String,
    /// Required session ID, or empty for the newest session.
    exact: String,
    /// Earliest creation time in epoch milliseconds.
    since_ms: Option<i64>,
    /// Session IDs that belong to other terminals.
    exclude: Vec<String>,
}

/// Read one row about a session.
///
/// Parameters: path - database; session - session ID; sql - query taking the ID; read - row decoder.
/// Returns: the decoded row, or None when it is missing or unreadable.
fn session_row<T>(path: &Path, session: &str, sql: &str, read: impl FnOnce(&Row) -> Result<T>) -> Option<T> {
    open(path, STATUS_WAIT).ok()?.query_row(sql, [session], read).ok()
}

/// Read when the latest turn started and ended.
///
/// Parameters: path - database; session - session ID; now_ms - epoch milliseconds.
/// Returns: start and end in epoch milliseconds, or None without usable times.
pub fn turn(path: &Path, session: &str, now_ms: i64) -> Option<(i64, Option<i64>)> {
    let sql = "SELECT time_busy, time_idle FROM session_v2 WHERE id=?";
    let (start, end): (i64, Option<i64>) =
        session_row(path, session, sql, |row| Ok((row.get(0)?, row.get(1)?)))?;
    let end = end.filter(|end| *end != 0);
    let known = |time: i64| 0 < time && time <= now_ms;
    (known(start) && end.is_none_or(known)).then_some((start, end.filter(|end| *end >= start)))
}

/// Read the goal set during the current turn.
///
/// Parameters: path - database; session - session ID.
/// Returns: the goal, or empty text without one.
pub fn goal(path: &Path, session: &str) -> String {
    let sql = "SELECT json_extract(m.data, '$.text') \
               FROM session_v2 s JOIN session_message m ON m.session_id=s.id \
               WHERE s.id=? AND (s.time_idle IS NULL OR s.time_busy > s.time_idle) \
               AND m.time_created >= s.time_busy AND m.type='synthetic' \
               AND json_valid(m.data) AND json_extract(m.data, '$.metadata.source')='goal' \
               ORDER BY m.time_created DESC LIMIT 1";
    let text: String = session_row(path, session, sql, |row| row.get(0)).unwrap_or_default();
    text.split_once("<untrusted_objective>")
        .and_then(|(_, rest)| rest.split_once("</untrusted_objective>"))
        .map(|(goal, _)| pytext::strip(goal).to_owned())
        .unwrap_or_default()
}

/// Tell whether the free limit ended the latest turn, and when to retry.
///
/// Parameters: path - database; session - session ID.
/// Returns: whether the session is blocked, and the retry time in epoch
///     milliseconds when OpenCode saved a usable one.
pub fn free_limit(path: &Path, session: &str) -> (bool, Option<i64>) {
    match refusal(path, session) {
        Ok(Some((Cell::Integer(created), Cell::Integer(delay)))) if created > 0 && delay >= 0 => {
            (true, created.checked_add(delay))
        }
        Ok(refused) => (refused.is_some(), None),
        Err(_) => (false, None),
    }
}

/// Find the conversation of a project.
///
/// Parameters: search - database and rules.
/// Returns: the session ID, or empty text when none matches.
pub fn find(search: &Search) -> String {
    candidates(search)
        .unwrap_or_default()
        .into_iter()
        .filter(|(_, _, id)| !id.is_empty() && !search.exclude.contains(id))
        .max()
        .map(|(_, _, id)| id)
        .unwrap_or_default()
}

/// Read the conversations of a project from both generations of tables.
///
/// Parameters: search - database and rules.
/// Returns: update time, creation time and ID of each, or the database error.
fn candidates(search: &Search) -> Result<Vec<(Option<i64>, Option<i64>, String)>> {
    let database = open(&search.path, LOOKUP_WAIT)?;
    let mut found = Vec::new();
    for table in ["session_v2", "session"] {
        let columns = database
            .prepare(&format!("PRAGMA table_info({table})"))?
            .query_map([], |row| row.get::<_, String>(1))?
            .collect::<Result<Vec<_>>>()?;
        if columns.is_empty() {
            continue;
        }
        let has = |name: &str| columns.iter().any(|column| column == name);
        let updated = if has("time_updated") { "time_updated" } else { "time_created" };
        let mut sql = format!("SELECT {updated}, time_created, id FROM {table} WHERE directory = ?");
        let mut values = vec![Cell::Text(search.directory.clone())];
        if has("parent_id") {
            sql += " AND parent_id IS NULL";
        }
        if !search.exact.is_empty() {
            sql += " AND id = ?";
            values.push(Cell::Text(search.exact.clone()));
        }
        if let Some(since) = search.since_ms {
            sql += " AND time_created >= ?";
            values.push(Cell::Integer(since));
        }
        let mut statement = database.prepare(&sql)?;
        let rows = statement.query_map(params_from_iter(values), |row| {
            Ok((row.get(0)?, row.get(1)?, row.get::<_, Option<String>>(2)?.unwrap_or_default()))
        })?;
        found.extend(rows.collect::<Result<Vec<_>>>()?);
        if !search.exact.is_empty() && !found.is_empty() {
            break;
        }
    }
    Ok(found)
}
