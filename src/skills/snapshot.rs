//! Reads of agents that keep a whole session in one file or database.
use super::{skill_of, truthy};
use crate::pytext::strip;
use rusqlite::{Connection, OpenFlags};
use serde_json::Value;
use std::fs;
use std::path::Path;
use std::time::Duration;

/// Finished tool calls of the new and the old OpenCode schema.
const QUERIES: [&str; 2] = [
    "SELECT COALESCE(
         CASE WHEN json_extract(data, '$.name') = 'skill'
             THEN COALESCE(json_extract(data, '$.state.input.id'), json_extract(data, '$.state.input.name')) END,
         CASE WHEN json_extract(data, '$.name') = 'read'
             AND lower(json_extract(data, '$.state.input.filePath')) LIKE '%/skill.md'
             THEN json_extract(data, '$.state.input.filePath') END)
     FROM session_part
     WHERE session_id = ? AND json_extract(data, '$.type') = 'tool'
         AND json_extract(data, '$.state.status') = 'completed'
     ORDER BY time_created, ordinal",
    "SELECT COALESCE(
         CASE WHEN json_extract(p.data, '$.tool') = 'skill'
             THEN COALESCE(json_extract(p.data, '$.state.input.name'), json_extract(p.data, '$.state.input.id')) END,
         CASE WHEN json_extract(p.data, '$.tool') = 'read'
             AND lower(json_extract(p.data, '$.state.input.filePath')) LIKE '%/skill.md'
             THEN json_extract(p.data, '$.state.input.filePath') END)
     FROM message AS m JOIN part AS p ON p.message_id = m.id
     WHERE m.session_id = ? AND json_extract(p.data, '$.type') = 'tool'
         AND json_extract(p.data, '$.state.status') = 'completed'
     ORDER BY p.time_created, p.rowid",
];

/// Read the skills of one session.
///
/// Parameters: provider - cline or opencode; home - its data directory; session - native ID.
/// Returns: the names in reading order; empty when the session cannot be read.
pub fn skills(provider: &str, home: &Path, session: &str) -> Vec<String> {
    if provider == "cline" {
        let path = home.join("data/sessions").join(session).join(format!("{session}.messages.json"));
        let document = fs::read(path).ok().and_then(|text| serde_json::from_slice(&text).ok());
        return cline(&document.unwrap_or(Value::Null));
    }
    let path = home.join("opencode/opencode.db");
    let mut found = Vec::new();
    if path.is_file() {
        for sql in QUERIES {
            // A database has one of the two schemas, so one query fails.
            let _ = opencode(&path, sql, session, &mut found);
        }
    }
    found
}

/// Read successful file reads of a Cline session.
///
/// Parameters: document - session file.
/// Returns: the skill names.
fn cline(document: &Value) -> Vec<String> {
    let messages = document["messages"].as_array().into_iter().flatten();
    messages
        .filter(|message| message["role"] == "user")
        .flat_map(|message| message["content"].as_array().into_iter().flatten())
        .filter(|part| {
            part["type"] == "tool_result" && part["name"] == "read_files" && !truthy(part.get("is_error"))
        })
        .flat_map(|part| part["content"].as_array().into_iter().flatten())
        .filter(|item| item["success"] == true)
        .filter_map(|item| skill_of(item["query"].as_str()?))
        .collect()
}

/// Read one OpenCode schema.
///
/// Parameters: path - database; sql - query; session - native ID; found - receives the names.
/// Returns: nothing, or the database error; earlier rows stay in `found`.
fn opencode(path: &Path, sql: &str, session: &str, found: &mut Vec<String>) -> rusqlite::Result<()> {
    let database =
        Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(Duration::from_millis(100))?;
    let mut statement = database.prepare(sql)?;
    let mut rows = statement.query([session])?;
    while let Some(row) = rows.next()? {
        // A row is a skill name, or the path of a skill file.
        let Ok(value) = row.get::<_, String>(0) else { continue };
        let value = strip(&value);
        let plain = !value.is_empty() && !value.contains(['/', '\\']);
        found.extend(skill_of(value).or_else(|| plain.then(|| value.to_owned())));
    }
    Ok(())
}
