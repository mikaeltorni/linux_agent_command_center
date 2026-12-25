//! Turns in OpenCode's database.

use super::{Span, LATEST};
use crate::token_usage::timestamp;
use rusqlite::types::ValueRef;
use rusqlite::{Connection, OpenFlags, Row};
use serde_json::Value;
use std::path::Path;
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
