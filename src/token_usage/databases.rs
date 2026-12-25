//! Reports in the SQLite databases of OpenCode and Antigravity.

use super::documents::LATEST;
use super::protobuf::Message;
use super::{positive, project_key, timestamp, Project, Usage};
use rusqlite::types::ValueRef;
use rusqlite::{Connection, OpenFlags, Result, Row};
use serde_json::Value;
use std::collections::HashSet;
use std::path::Path;
use std::time::Duration;

/// Open a database for reading.
///
/// Parameters: path - database file.
/// Returns: the connection, or the database error.
fn open(path: &Path) -> Result<Connection> {
    let database = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(Duration::from_secs(1))?;
    Ok(database)
}

/// Keep what was read when a database fails.
///
/// Parameters: path - database file; read - result of the read.
/// Returns: nothing.
fn report(path: &Path, read: Result<()>) {
    if let Err(error) = read {
        eprintln!("cannot read {}: {error}", path.display());
    }
}

/// Read a column as text.
///
/// Parameters: row - result row; index - column.
/// Returns: the text, empty for other types.
fn text<'a>(row: &'a Row, index: usize) -> &'a str {
    row.get_ref(index).ok().and_then(|value| value.as_str().ok()).unwrap_or_default()
}

/// Read the assistant messages of OpenCode.
///
/// Parameters: path - database file; since - start of the longest rate window.
/// Returns: the usage.
pub fn opencode(path: &Path, since: f64) -> Usage {
    let mut usage = Usage::default();
    report(path, open(path).and_then(|database| opencode_messages(&database, since, &mut usage)));
    usage
}

/// List the first column of a query.
///
/// Parameters: database - connection; query - SQL text; column - column to read.
/// Returns: its texts, or the database error.
fn names(database: &Connection, query: &str, column: usize) -> Result<HashSet<String>> {
    database.prepare(query)?.query_map([], |row| row.get(column))?.collect()
}

/// Read both message tables of OpenCode. A migrated message is in both.
///
/// Parameters: database - connection; since - start of the longest rate window; usage - sums to extend.
/// Returns: nothing, or the database error.
fn opencode_messages(database: &Connection, since: f64, usage: &mut Usage) -> Result<()> {
    let tables = names(database, "SELECT name FROM sqlite_master WHERE type='table'", 0)?;
    let mut queries = Vec::new();
    if tables.contains("message") {
        let columns = names(database, "PRAGMA table_info(message)", 1)?;
        let id = if columns.contains("id") { "m.id" } else { "NULL" };
        queries.push(if tables.contains("session") && columns.contains("session_id") {
            format!("SELECT {id}, m.time_created, m.data, s.directory, NULL FROM message m LEFT JOIN session s ON s.id=m.session_id")
        } else {
            format!("SELECT {id}, m.time_created, m.data, NULL, NULL FROM message m")
        });
    }
    if tables.contains("session_message") {
        queries.push(
            "SELECT m.id, m.time_created, m.data, s.directory, m.type FROM session_message m \
             LEFT JOIN session_v2 s ON s.id=m.session_id WHERE m.type='assistant'"
                .to_string(),
        );
    }
    let (mut seen, mut project) = (HashSet::new(), Project::default());
    for query in queries {
        let mut statement = database.prepare(&query)?;
        let mut rows = statement.query([])?;
        while let Some(row) = rows.next()? {
            let id = text(row, 0);
            if seen.contains(id) {
                continue;
            }
            let message: Value = serde_json::from_str(text(row, 2)).unwrap_or_default();
            if text(row, 4) != "assistant" && message["role"] != "assistant" {
                continue;
            }
            let tokens = opencode_tokens(&message["tokens"]);
            let time = match row.get_ref(1)? {
                ValueRef::Integer(number) => Value::from(number),
                ValueRef::Real(number) => Value::from(number),
                other => Value::from(other.as_str().unwrap_or_default()),
            };
            if let Some(at) = timestamp(&time).filter(|_| tokens > 0) {
                usage.add(at, tokens, tokens, project.of(text(row, 3)), since);
                if !id.is_empty() {
                    seen.insert(id.to_string());
                }
            }
        }
    }
    Ok(())
}

/// Sum the tokens of an OpenCode message, preferring its own total.
///
/// Parameters: tokens - counters.
/// Returns: the processed tokens.
fn opencode_tokens(tokens: &Value) -> i64 {
    if let Some(total) = tokens["total"].as_i64() {
        return total;
    }
    let cache = &tokens["cache"];
    [&tokens["input"], &tokens["output"], &tokens["reasoning"], &cache["read"], &cache["write"]].into_iter().map(positive).sum()
}

/// Read the model calls of an Antigravity conversation.
///
/// Parameters: path - conversation file; since - start of the longest rate window.
/// Returns: the usage.
pub fn antigravity(path: &Path, since: f64) -> Usage {
    let mut usage = Usage::default();
    report(path, open(path).and_then(|database| antigravity_calls(&database, since, &mut usage)));
    usage
}

/// Read the usage in the metadata of every step.
///
/// Parameters: database - connection; since - start of the longest rate window; usage - sums to extend.
/// Returns: nothing, or the database error.
fn antigravity_calls(database: &Connection, since: f64, usage: &mut Usage) -> Result<()> {
    let workspace = database.query_row("SELECT data FROM trajectory_metadata_blob LIMIT 1", [], |row| Ok(workspace(blob(row))));
    let project = project_key(&workspace.unwrap_or_default());
    let mut statement = database.prepare("SELECT metadata FROM steps ORDER BY idx")?;
    let mut rows = statement.query([])?;
    while let Some(row) = rows.next()? {
        let step = Message::read(blob(row));
        let Some(counts) = step.bytes(9).next_back().map(Message::read) else { continue };
        let tokens = counts.number(3);
        let processed = tokens + counts.number(2) + counts.number(5);
        // The end of the step, or else its start.
        let at = step.bytes(8).chain(step.bytes(1)).next().map_or(0, |time| Message::read(time).number(1)) as f64;
        if processed > 0 && at > 0.0 && at < LATEST {
            usage.add(at, tokens, processed, &project, since);
        }
    }
    Ok(())
}

/// Read the first column as bytes.
///
/// Parameters: row - result row.
/// Returns: the bytes, empty for other types.
fn blob<'a>(row: &'a Row) -> &'a [u8] {
    match row.get_ref(0) {
        Ok(ValueRef::Blob(bytes)) => bytes,
        _ => &[],
    }
}

/// Find the directory of a conversation.
///
/// Parameters: data - conversation metadata.
/// Returns: the directory, empty when it is not recorded.
fn workspace(data: &[u8]) -> String {
    let metadata = Message::read(data);
    let address = metadata.bytes(1).find_map(|entry| Message::read(entry).bytes(1).next().map(<[u8]>::to_vec));
    let address = String::from_utf8_lossy(&address.unwrap_or_default()).into_owned();
    address.strip_prefix("file://").map(percent_decoded).unwrap_or_default()
}

/// Decode the %XX parts of an address.
///
/// Parameters: text - encoded path.
/// Returns: the path.
fn percent_decoded(text: &str) -> String {
    let (mut bytes, mut rest) = (Vec::new(), text.as_bytes());
    while let Some((byte, after)) = rest.split_first() {
        let code = after.get(..2).filter(|_| *byte == b'%').and_then(|pair| u8::from_str_radix(std::str::from_utf8(pair).ok()?, 16).ok());
        bytes.push(code.unwrap_or(*byte));
        rest = if code.is_some() { &after[2..] } else { after };
    }
    String::from_utf8_lossy(&bytes).into_owned()
}
