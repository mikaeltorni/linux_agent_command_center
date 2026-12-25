//! Reads the turns of an OpenCode session from its database.

use super::content::{plain, source, text};
use crate::clock::{iso_micros, iso_time, parse_iso};
use crate::nvidia_proxy::translate::truthy;
use crate::pytext::strip;
use crate::worktree::extract;
use regex::Regex;
use rusqlite::types::{Value as Cell, ValueRef};
use rusqlite::{Connection, OpenFlags, Row};
use serde::Serialize;
use serde_json::{Value, json};
use std::path::Path;
use std::sync::LazyLock;
use std::time::Duration;

/// Longest wait for a database that OpenCode writes to.
const BUSY_WAIT: Duration = Duration::from_secs(5);
/// Numbers above this count milliseconds instead of seconds.
const MILLISECONDS_FROM: f64 = 1e10;
/// First second after the last year Python can show.
const END_OF_TIME: f64 = 253_402_300_800.0;

/// Mention of an attached picture.
static IMAGE_MENTION: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\[Image\s+\d+\]").expect("valid pattern"));
/// File name of a picture.
static IMAGE_NAME: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\.(?:png|jpe?g|gif|webp|bmp)\n?$").expect("valid pattern"));
/// Objective that OpenCode repeats while a goal is active.
static OBJECTIVE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?s)<untrusted_objective>(.*?)</untrusted_objective>").expect("valid pattern")
});

/// One prompt or reply.
#[derive(Debug, PartialEq, Serialize)]
pub struct Turn {
    /// `user` or `agent`.
    role: &'static str,
    /// Visible text.
    text: String,
    /// Sources of the attached pictures.
    #[serde(rename = "_images", skip_serializing_if = "Vec::is_empty")]
    images: Vec<String>,
    /// Time of the message in UTC.
    #[serde(skip_serializing_if = "String::is_empty")]
    at: String,
}

/// Read the turns of a session.
///
/// Parameters: path - OpenCode's database; session - session ID.
/// Returns: the turns in order, and log messages as `[level, text]`.
pub fn turns(path: &Path, session: &str) -> (Vec<Turn>, Vec<Value>) {
    let mut events = Vec::new();
    if !path.is_file() {
        return (Vec::new(), events);
    }
    let database = match open(path) {
        Ok(database) => database,
        Err(error) => {
            events.push(json!(["warning", format!("opencode conversation read failed id={session} error={error}")]));
            return (Vec::new(), events);
        }
    };
    match current(&database, session) {
        Ok(Some(turns)) => return (turns, events),
        Ok(None) => {}
        // Older versions of OpenCode do not have these tables.
        Err(error) => {
            events.push(json!(["debug", format!("opencode v2 history unavailable id={session} error={error}")]));
        }
    }
    let mut turns = Vec::new();
    if let Err(error) = legacy(&database, session, &mut turns) {
        events.push(json!(["warning", format!("opencode conversation read failed id={session} error={error}")]));
    }
    (turns, events)
}

/// Open a database for reading only.
///
/// Parameters: path - OpenCode's database.
/// Returns: the connection, or an error of the database.
fn open(path: &Path) -> rusqlite::Result<Connection> {
    let database =
        Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(BUSY_WAIT)?;
    Ok(database)
}

/// Read the turns from the tables of OpenCode 2.
///
/// Parameters: database - open database; session - session ID.
/// Returns: the turns, or None when the session has no rows there.
fn current(database: &Connection, session: &str) -> rusqlite::Result<Option<Vec<Turn>>> {
    let mut statement = database.prepare(
        "SELECT id, type, time_created, data FROM session_message WHERE session_id = ? \
         ORDER BY COALESCE(seq, 0), time_created, rowid",
    )?;
    let mut rows = statement.query([session])?;
    let (mut turns, mut found) = (Vec::new(), false);
    while let Some(row) = rows.next()? {
        found = true;
        let Some(data) = document(row, 3)?.filter(Value::is_object) else { continue };
        let (role, text) = match row.get_ref(1)?.as_str().unwrap_or_default() {
            "user" => ("user", user_text(&data)),
            "synthetic" => ("user", goal_prompt(&data)),
            "assistant" => {
                let mut reply = text(&data["content"]);
                if reply.is_empty() {
                    // A database without this table has no more text to offer.
                    reply = part_texts(database, &row.get(0)?).unwrap_or_default();
                }
                ("agent", reply)
            }
            _ => continue,
        };
        if text.is_empty() {
            continue;
        }
        let images = match (role, data["files"].as_array()) {
            ("user", Some(files)) => files.iter().filter_map(image).collect(),
            _ => Vec::new(),
        };
        turns.push(Turn { role, text, images, at: stamp(row.get_ref(2)?) });
    }
    Ok(found.then_some(turns))
}

/// Read the text parts of one reply.
///
/// Parameters: database - open database; message - message ID.
/// Returns: the visible parts, one per line.
fn part_texts(database: &Connection, message: &Cell) -> rusqlite::Result<String> {
    let mut statement = database.prepare(
        "SELECT data FROM session_part WHERE message_id = ? AND type = 'text' \
         ORDER BY ordinal, time_created, rowid",
    )?;
    let mut rows = statement.query([message])?;
    let mut parts = Vec::new();
    while let Some(row) = rows.next()? {
        parts.extend(document(row, 0)?.map(|part| visible(&part)).filter(|text| !text.is_empty()));
    }
    Ok(parts.join("\n"))
}

/// Read the turns from the tables of older versions.
///
/// Parameters: database - open database; session - session ID; turns - receives the turns read before an error.
/// Returns: None, or an error of the database.
fn legacy(database: &Connection, session: &str, turns: &mut Vec<Turn>) -> rusqlite::Result<()> {
    let mut statement = database.prepare(
        "SELECT m.id, m.data, p.data, m.time_created FROM message AS m \
         JOIN part AS p ON p.message_id = m.id WHERE m.session_id = ? \
         ORDER BY m.time_created, m.rowid, p.time_created, p.rowid",
    )?;
    let mut rows = statement.query([session])?;
    let mut last = None;
    while let Some(row) = rows.next()? {
        let (Some(message), Some(part)) = (document(row, 1)?, document(row, 2)?) else { continue };
        let role = match message["role"].as_str() {
            Some("user") => "user",
            Some("assistant") => "agent",
            _ => continue,
        };
        let text = visible(&part);
        let picture = if role == "user" { image(&part) } else { None };
        if text.is_empty() && picture.is_none() {
            continue;
        }
        let id: Cell = row.get(0)?;
        if last.as_ref() != Some(&id) {
            turns.push(Turn { role, text, images: Vec::new(), at: stamp(row.get_ref(3)?) });
            last = Some(id);
        } else if let Some(turn) = turns.last_mut().filter(|_| !text.is_empty()) {
            if !turn.text.is_empty() {
                turn.text.push('\n');
            }
            turn.text.push_str(&text);
        }
        if let (Some(picture), Some(turn)) = (picture, turns.last_mut()) {
            turn.images.push(picture);
            let mention = format!("[Image {}]", turn.images.len());
            if !turn.text.contains(&mention) {
                turn.text = strip(&format!("{} {mention}", turn.text)).to_owned();
            }
        }
    }
    Ok(())
}

/// Decode a JSON column.
///
/// Parameters: row - result row; column - its position.
/// Returns: the document, or None for other data.
fn document(row: &Row, column: usize) -> rusqlite::Result<Option<Value>> {
    Ok(match row.get_ref(column)? {
        ValueRef::Text(bytes) | ValueRef::Blob(bytes) => extract::parse(bytes),
        _ => None,
    })
}

/// Read a part that OpenCode shows.
///
/// Parameters: part - message part.
/// Returns: its text, or empty text for hidden parts.
fn visible(part: &Value) -> String {
    if !part.is_object() || truthy(&part["synthetic"]) || truthy(&part["ignored"]) {
        return String::new();
    }
    text(part)
}

/// Read a prompt and name the attachments it does not mention.
///
/// Parameters: data - user message.
/// Returns: the prompt.
fn user_text(data: &Value) -> String {
    let mut prompt = strip(&plain(&data["text"])).to_owned();
    if prompt.is_empty() {
        prompt = text(&data["content"]);
    }
    let Some(files) = data["files"].as_array().filter(|files| !files.is_empty()) else { return prompt };
    if IMAGE_MENTION.is_match(&prompt) {
        return prompt;
    }
    for (index, file) in files.iter().enumerate() {
        let mention = plain(&file["mention"]["text"]);
        if !mention.is_empty() {
            prompt = format!("{prompt} {mention}");
        } else if mime(file).starts_with("image/") || IMAGE_NAME.is_match(&plain(&file["name"])) {
            prompt = format!("{prompt} [Image {}]", index + 1);
        }
    }
    strip(&prompt).to_owned()
}

/// Read a goal from a generated message.
///
/// Parameters: data - generated message.
/// Returns: the `/goal` prompt, or empty text for other messages.
fn goal_prompt(data: &Value) -> String {
    if data["metadata"]["source"] != "goal" {
        return String::new();
    }
    let message = plain(&data["text"]);
    match OBJECTIVE.captures(&message).map(|found| strip(found.get(1).map_or("", |text| text.as_str())).to_owned()) {
        Some(objective) if objective.is_empty() || objective.starts_with("/goal") => objective,
        Some(objective) => format!("/goal {objective}"),
        None => String::new(),
    }
}

/// Read the media type of a file.
///
/// Parameters: file - file record.
/// Returns: the type, or empty text.
fn mime(file: &Value) -> String {
    plain(if truthy(&file["mime"]) { &file["mime"] } else { &file["mimeType"] })
}

/// Read an attached picture.
///
/// Parameters: file - file record or message part.
/// Returns: its source, or None for anything but a picture.
fn image(file: &Value) -> Option<String> {
    let is_file = file.get("type").is_none_or(|kind| kind == "file");
    (is_file && mime(file).starts_with("image/")).then(|| source(file, "image/png"))
}

/// Write the time of a message.
///
/// Parameters: value - seconds, milliseconds or an ISO time.
/// Returns: the ISO time in UTC, or empty text for an unknown time.
fn stamp(value: ValueRef) -> String {
    let number = match value {
        ValueRef::Integer(number) => number as f64,
        ValueRef::Real(number) => number,
        ValueRef::Text(bytes) => {
            let text = String::from_utf8_lossy(bytes);
            return parse_iso(strip(&text)).map(iso_micros).unwrap_or_default();
        }
        _ => return String::new(),
    };
    let seconds = if number > MILLISECONDS_FROM { number / 1000.0 } else { number };
    if seconds > 0.0 && seconds < END_OF_TIME { iso_time(seconds) } else { String::new() }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An impossible time is unknown instead of an error.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn writes_message_times() {
        assert_eq!(stamp(ValueRef::Integer(1_700_000_000_250)), "2023-11-14T22:13:20.250000+00:00");
        assert_eq!(stamp(ValueRef::Integer(1_700_000_000)), "2023-11-14T22:13:20+00:00");
        assert_eq!(stamp(ValueRef::Text(b"2026-01-02T03:04:05Z")), "2026-01-02T03:04:05+00:00");
        assert_eq!(stamp(ValueRef::Integer(i64::MAX)), "");
        assert_eq!(stamp(ValueRef::Null), "");
    }

    /// Only a goal becomes a prompt.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn reads_goals() {
        let text = "x <untrusted_objective>\n ship it \n</untrusted_objective>";
        assert_eq!(goal_prompt(&json!({"metadata": {"source": "goal"}, "text": text})), "/goal ship it");
        assert_eq!(goal_prompt(&json!({"metadata": {"source": "shell"}, "text": text})), "");
    }
}
