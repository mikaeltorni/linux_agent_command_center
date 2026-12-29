//! Turns in OpenCode's database.

use super::{truthy, Span, LATEST};
use crate::state::home_dir;
use crate::token_usage::timestamp;
use rusqlite::types::{Value as Cell, ValueRef};
use rusqlite::{Connection, OpenFlags, Row};
use serde_json::Value;
use std::ffi::{CStr, CString};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Read finished replies that did not end in a rate limit.
///
/// Parameters: path - database.
/// Returns: the active periods, or the database error.
pub fn opencode(path: &Path) -> rusqlite::Result<Vec<Span>> {
    let database =
        Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(Duration::from_secs(1))?;
    let mut statement = database.prepare(
        "SELECT id, json_extract(data, '$.time.created'), json_extract(data, '$.time.completed'),
                json_extract(data, '$.error.data.statusCode')
         FROM message
         WHERE json_valid(data) AND json_extract(data, '$.role') = 'assistant'
             AND json_extract(data, '$.time.completed') IS NOT NULL",
    )?;
    let mut rows = statement.query([])?;
    let mut spans = Vec::new();
    while let Some(row) = rows.next()? {
        let status = column(row, 3)?;
        if status == "429" || status.as_f64() == Some(429.0) {
            continue;
        }
        let (Some(start), Some(end)) = (timestamp(&column(row, 1)?), timestamp(&column(row, 2)?)) else { continue };
        if 0.0 < start && start < end && end < LATEST {
            let id = column(row, 0)?;
            let id = id.as_str().map_or_else(|| id.to_string(), str::to_owned);
            spans.push((format!("opencode:{id}"), start, end));
        }
    }
    Ok(spans)
}

/// Read a column of any type.
///
/// Parameters: row - result row; index - column.
/// Returns: the JSON value, null for other types.
fn column(row: &Row, index: usize) -> rusqlite::Result<Value> {
    Ok(match row.get_ref(index)? {
        ValueRef::Integer(number) => number.into(),
        ValueRef::Real(number) => number.into(),
        ValueRef::Text(text) => String::from_utf8_lossy(text).into(),
        _ => Value::Null,
    })
}

/// Print one Boolean database decision.
///
/// Parameters: value - decision.
/// Returns: the same decision.
fn flag(value: bool) -> bool {
    eprintln!("result={value}");
    value
}

/// Print one OpenCode recovery state.
///
/// Parameters: text - open, interrupted or empty state; end_ns - interruption time.
/// Returns: the state and end time.
fn state(text: &str, end_ns: i64) -> (String, i64) {
    eprintln!("result={text} end_ns={end_ns}");
    (text.to_owned(), end_ns)
}

/// Open one database without write permission and with Python's one-second wait.
///
/// Parameters: path - database path.
/// Returns: the read-only connection or the SQLite error.
fn read_only(path: &Path) -> rusqlite::Result<Connection> {
    eprintln!("read_only path={path:?}");
    let database = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(Duration::from_secs(1))?;
    eprintln!("result=true");
    Ok(database)
}

/// Apply Python truthiness to an owned SQLite value.
///
/// Parameters: value - SQLite value.
/// Returns: false only for null, zero or empty values.
fn cell_truthy(value: &Cell) -> bool {
    let result = match value {
        Cell::Null => false,
        Cell::Integer(number) => *number != 0,
        Cell::Real(number) => *number != 0.0,
        Cell::Text(text) => !text.is_empty(),
        Cell::Blob(bytes) => !bytes.is_empty(),
    };
    eprintln!("result={result}");
    result
}

/// Compare a SQLite value with Python's integer zero.
///
/// Parameters: value - SQLite value.
/// Returns: true for integer or real zero only.
fn cell_zero(value: &Cell) -> bool {
    let result = match value {
        Cell::Integer(number) => *number == 0,
        Cell::Real(number) => *number == 0.0,
        _ => false,
    };
    eprintln!("result={result}");
    result
}

/// Borrow text from a SQLite value without coercing other types.
///
/// Parameters: value - SQLite value.
/// Returns: text only for a SQLite text cell.
fn text(value: &Cell) -> Option<&str> {
    let result = if let Cell::Text(text) = value { Some(text.as_str()) } else { None };
    eprintln!("result={}", result.is_some());
    result
}

/// Convert an exact integer millisecond time to a valid nanosecond cutoff.
///
/// Parameters: value - milliseconds; boot_ns - exclusive boot cutoff.
/// Returns: nanoseconds when positive, below boot and representable.
fn integer_ns(value: i64, boot_ns: i64) -> Option<i64> {
    let result = value.checked_mul(1_000_000).filter(|ns| *ns > 0 && *ns < boot_ns);
    eprintln!("result={}", result.is_some());
    result
}

/// Validate the latest user message time, accepting SQLite integer or real time.
///
/// Parameters: value - SQLite time in milliseconds; boot_ns - exclusive boot cutoff.
/// Returns: whether the time is positive and below boot.
fn user_time_valid(value: &Cell, boot_ns: i64) -> bool {
    let result = match value {
        Cell::Integer(number) => integer_ns(*number, boot_ns).is_some(),
        Cell::Real(number) => {
            let ns = *number * 1_000_000.0;
            ns > 0.0 && ns < boot_ns as f64
        }
        _ => false,
    };
    eprintln!("result={result}");
    result
}

/// Expand a path like Python's expanduser, including named accounts.
///
/// Parameters: path - configured path.
/// Returns: the expanded path or Python's unknown-home error.
fn expand_user(path: &str) -> Result<PathBuf, String> {
    eprintln!("expand_user path={path}");
    if path == "~" {
        let result = home_dir();
        eprintln!("result=true");
        return Ok(result);
    }
    if let Some(rest) = path.strip_prefix("~/") {
        let result = home_dir().join(rest);
        eprintln!("result=true");
        return Ok(result);
    }
    if let Some(rest) = path.strip_prefix('~') {
        let (user, slash) = rest.split_once('/').unwrap_or((rest, ""));
        if !user.is_empty() {
            let Ok(user) = CString::new(user) else {
                eprintln!("result=false");
                return Err("Could not determine home directory.".into());
            };
            // SAFETY: zero is a valid initial passwd; all pointers refer to live, writable storage.
            let mut entry: libc::passwd = unsafe { std::mem::zeroed() };
            let mut buffer = vec![0_u8; 16_384];
            let mut found = std::ptr::null_mut();
            // SAFETY: getpwnam_r writes only to the supplied entry, buffer and result pointer.
            let status = unsafe {
                libc::getpwnam_r(user.as_ptr(), &mut entry, buffer.as_mut_ptr().cast(), buffer.len(), &mut found)
            };
            if status != 0 || found.is_null() || entry.pw_dir.is_null() {
                eprintln!("result=false");
                return Err("Could not determine home directory.".into());
            }
            // SAFETY: getpwnam_r returned a valid entry whose pw_dir remains live in the supplied storage.
            let directory = unsafe { CStr::from_ptr(entry.pw_dir) };
            let home = PathBuf::from(directory.to_string_lossy().into_owned());
            let result = if slash.is_empty() { home } else { home.join(slash) };
            eprintln!("result=true");
            return Ok(result);
        }
    }
    eprintln!("result=true");
    Ok(PathBuf::from(path))
}

/// Locate OpenCode's database under a saved data home.
///
/// Parameters: data_home - saved XDG data home or empty for the default.
/// Returns: the database path or the unknown-home error.
pub fn opencode_session_database(data_home: &str) -> Result<PathBuf, String> {
    eprintln!("opencode_session_database data_home={data_home}");
    let base = if data_home.is_empty() { home_dir().join(".local/share") } else { expand_user(data_home)? };
    let result = base.join("opencode").join("opencode.db");
    eprintln!("result=true");
    Ok(result)
}

/// Look up one exact top-level Cline conversation without modifying local data.
///
/// Parameters: session_id - native identity; database - session index; sessions - manifest root.
/// Returns: whether the index or fallback manifest identifies a top-level conversation.
pub fn cline_local_session_exists(session_id: &str, database: &Path, sessions: &Path) -> bool {
    eprintln!("cline_local_session_exists session={session_id} database={database:?}");
    if session_id.is_empty() || matches!(session_id, "." | "..")
        || session_id.contains('/') || session_id.contains('\\')
    {
        return flag(false);
    }
    if database.is_absolute() {
        if let Ok(database) = read_only(database) {
            let row = database.query_row("SELECT is_subagent FROM sessions WHERE session_id = ?",
                [session_id], |row| row.get::<_, Cell>(0));
            if let Ok(value) = row {
                return flag(cell_zero(&value));
            }
        }
    }
    let path = sessions.join(session_id).join(format!("{session_id}.json"));
    let result = fs::read(path).ok().and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
        .and_then(|value| value.as_object().cloned()).is_some_and(|manifest| {
            manifest.get("session_id").and_then(Value::as_str) == Some(session_id)
                && !manifest.get("is_subagent").is_some_and(truthy)
                && !manifest.get("parent_session_id").is_some_and(truthy)
        });
    flag(result)
}

/// One tool row: tool, status, provider-executed and interrupted values.
type ToolRow = (Cell, Cell, Cell, Cell);

/// Apply OpenCode's reply and tool rules after the rows have been read.
///
/// Parameters: created - reply milliseconds; finish - finish marker; completed - completion milliseconds;
///     error - error name; tools - tool rows; boot_ns - exclusive boot cutoff.
/// Returns: open, interrupted with end time, or empty.
fn recovery_answer(created: &Cell, finish: &Cell, completed: &Cell, error: &Cell,
    tools: &[ToolRow], boot_ns: i64) -> (String, i64) {
    eprintln!("recovery_answer tools={} boot_ns={boot_ns}", tools.len());
    let waiting = tools.iter().any(|(tool, status, _, interrupted)| {
        matches!(text(tool), Some("question" | "plan_exit"))
            && (matches!(text(status), Some("pending" | "running")) || cell_truthy(interrupted))
    });
    let has_calls = tools.iter().any(|(_, status, provider, interrupted)| {
        !cell_truthy(provider) && !(text(status) == Some("error") && cell_truthy(interrupted))
    });
    if waiting {
        return state("", 0);
    }
    let Cell::Integer(created) = created else { return state("", 0) };
    if integer_ns(*created, boot_ns).is_none() {
        return state("", 0);
    }
    if text(error) == Some("MessageAbortedError") {
        if let Cell::Integer(completed) = completed {
            if created <= completed {
                if let Some(end_ns) = integer_ns(*completed, boot_ns) {
                    return state("interrupted", end_ns);
                }
            }
        }
    }
    let open = !cell_truthy(error) && text(finish) != Some("error") && (
        !cell_truthy(completed) || !cell_truthy(finish)
            || matches!(text(finish), Some("tool-calls" | "unknown")) || has_calls
    );
    state(if open { "open" } else { "" }, 0)
}

/// Classify an OpenCode v2 session from session_v2, session_message and session_part.
/// Parameters: database - open read-only SQLite connection; session_id - exact session; boot_ns - exclusive boot cutoff.
/// Returns: Some((state, end_ns)) when a session_v2 row exists, or None to fall back to v1 tables.
fn opencode_v2_recovery_turn_state(database: &Connection, session_id: &str, boot_ns: i64) -> Option<(String, i64)> {
    eprintln!("opencode_v2_recovery_turn_state session={session_id} boot_ns={boot_ns}");
    let row = database.query_row(
        "SELECT time_busy, time_idle, idle_outcome FROM session_v2 WHERE id = ?",
        [session_id],
        |row| Ok((row.get::<_, Cell>(0)?, row.get::<_, Cell>(1)?, row.get::<_, Cell>(2)?)),
    ).ok()?;
    let (busy_cell, idle_cell, outcome_cell) = row;
    let Cell::Integer(time_busy) = busy_cell else {
        let result = state("", 0);
        eprintln!("result={result:?}");
        return Some(result);
    };
    if integer_ns(time_busy, boot_ns).is_none() {
        let result = state("", 0);
        eprintln!("result={result:?}");
        return Some(result);
    }
    let waiting = database.prepare(
        "SELECT json_extract(data, '$.name'), json_extract(data, '$.state.status'),
                json_extract(data, '$.state.metadata.interrupted')
         FROM session_part
         WHERE session_id = ? AND type = 'tool' AND time_created >= ?",
    ).ok().and_then(|mut stmt| {
        let rows = stmt.query_map(rusqlite::params![session_id, time_busy], |row| {
            Ok((row.get::<_, Cell>(0)?, row.get::<_, Cell>(1)?, row.get::<_, Cell>(2)?))
        }).ok()?;
        let tools: Vec<(Cell, Cell, Cell)> = rows.collect::<rusqlite::Result<_>>().ok()?;
        Some(tools.iter().any(|(name, status, interrupted)| {
            matches!(text(name), Some("question" | "plan_exit"))
                && (matches!(text(status), Some("pending" | "running")) || cell_truthy(interrupted))
        }))
    }).unwrap_or(false);
    if waiting {
        let result = state("", 0);
        eprintln!("result={result:?}");
        return Some(result);
    }
    let result = match idle_cell {
        Cell::Integer(time_idle) if time_idle >= time_busy => {
            let outcome = text(&outcome_cell).map(str::to_owned).or_else(|| {
                database.query_row(
                    "SELECT json_extract(data, '$.outcome') FROM session_message
                     WHERE session_id = ? AND type = 'idle' AND time_created >= ?
                     ORDER BY seq DESC, time_created DESC LIMIT 1",
                    rusqlite::params![session_id, time_busy],
                    |row| row.get::<_, Option<String>>(0),
                ).ok().flatten()
            });
            if matches!(outcome.as_deref(), Some("interrupted" | "aborted")) {
                if let Some(end_ns) = integer_ns(time_idle, boot_ns) {
                    state("interrupted", end_ns)
                } else {
                    state("", 0)
                }
            } else {
                state("", 0)
            }
        }
        _ => state("open", 0),
    };
    eprintln!("result={result:?}");
    Some(result)
}

/// Read the latest saved OpenCode prompt and classify its recovery state.
///
/// Parameters: path - native database; session_id - exact session; turn_id - saved user message;
///     boot_ns - exclusive current-boot cutoff.
/// Returns: open, interrupted with end nanoseconds, or empty on any unusable input.
pub fn opencode_recovery_turn_state(path: &Path, session_id: &str, turn_id: &str, boot_ns: i64) -> (String, i64) {
    eprintln!("opencode_recovery_turn_state session={session_id} turn={turn_id} boot_ns={boot_ns}");
    if turn_id.is_empty() {
        return state("", 0);
    }
    let absolute = fs::canonicalize(path).or_else(|_| std::path::absolute(path)).unwrap_or_else(|_| path.to_path_buf());
    let Ok(database) = read_only(&absolute) else { return state("", 0) };
    if database.execute("BEGIN", []).is_err() {
        return state("", 0);
    }
    if let Some(v2) = opencode_v2_recovery_turn_state(&database, session_id, boot_ns) {
        return v2;
    }
    let user = database.query_row(
        "SELECT id, time_created FROM message
         WHERE session_id = ? AND json_extract(data, '$.role') = 'user'
         ORDER BY time_created DESC, id DESC LIMIT 1",
        [session_id], |row| Ok((row.get::<_, String>(0)?, row.get::<_, Cell>(1)?)),
    );
    let Ok((identity, user_created)) = user else { return state("", 0) };
    if identity != turn_id || !user_time_valid(&user_created, boot_ns) {
        return state("", 0);
    }
    let reply = database.query_row(
        "SELECT id, time_created, json_extract(data, '$.finish'),
                json_extract(data, '$.time.completed'), json_extract(data, '$.error.name')
         FROM message WHERE session_id = ? AND json_extract(data, '$.role') = 'assistant'
           AND json_extract(data, '$.parentID') = ?
         ORDER BY time_created DESC, id DESC LIMIT 1",
        [session_id, turn_id], |row| Ok((row.get::<_, String>(0)?, row.get::<_, Cell>(1)?,
            row.get::<_, Cell>(2)?, row.get::<_, Cell>(3)?, row.get::<_, Cell>(4)?)),
    );
    let (message_id, created, finish, completed, error) = match reply {
        Ok(row) => row,
        Err(rusqlite::Error::QueryReturnedNoRows) => return state("open", 0),
        Err(_) => return state("", 0),
    };
    let Ok(mut statement) = database.prepare(
        "SELECT json_extract(data, '$.tool'), json_extract(data, '$.state.status'),
                json_extract(data, '$.metadata.providerExecuted'),
                json_extract(data, '$.state.metadata.interrupted')
         FROM part WHERE session_id = ? AND message_id = ? AND json_extract(data, '$.type') = 'tool'",
    ) else {
        return state("", 0);
    };
    let Ok(rows) = statement.query_map([session_id, message_id.as_str()], |row| {
        Ok((row.get::<_, Cell>(0)?, row.get::<_, Cell>(1)?, row.get::<_, Cell>(2)?, row.get::<_, Cell>(3)?))
    }) else {
        return state("", 0);
    };
    let Ok(tools) = rows.collect::<rusqlite::Result<Vec<ToolRow>>>() else { return state("", 0) };
    recovery_answer(&created, &finish, &completed, &error, &tools, boot_ns)
}
