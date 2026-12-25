//! Read the conversation file that a Codex process has open.

use crate::clock;
use serde_json::Value;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader};
use std::path::{Path, PathBuf};

/// List the conversation files that a process has open.
/// Parameters: id - process.
/// Returns: descriptor numbers and paths, or an error when the process cannot be inspected.
pub fn open_files(id: i32) -> io::Result<Vec<(String, PathBuf)>> {
    let mut found = Vec::new();
    for entry in fs::read_dir(format!("/proc/{id}/fd"))? {
        let entry = entry?;
        let path = match fs::read_link(entry.path()) {
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            other => other?,
        };
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        if name.starts_with("rollout-") && name.trim_end_matches(" (deleted)").ends_with(".jsonl") {
            found.push((entry.file_name().to_string_lossy().into_owned(), path));
        }
    }
    Ok(found)
}

/// Tell whether the turn that a process last wrote began after a time and has ended.
/// Parameters: id - Codex process; home - account directory; since - epoch microseconds.
/// Returns: true only when exactly one conversation is open for writing and it is finished.
pub fn finished_since(id: i32, home: &Path, since: i64) -> bool {
    let sessions = home.join("sessions");
    let sessions = sessions.canonicalize().unwrap_or(sessions);
    let Ok(files) = open_files(id) else { return false };
    let mut written: Vec<PathBuf> = Vec::new();
    for (descriptor, path) in files {
        if !path.starts_with(&sessions) || path.extension().is_none_or(|suffix| suffix != "jsonl") {
            continue;
        }
        let info = fs::read_to_string(format!("/proc/{id}/fdinfo/{descriptor}")).unwrap_or_default();
        let flags = info.lines().find_map(|line| line.strip_prefix("flags:")).and_then(|text| i32::from_str_radix(text.trim(), 8).ok()).unwrap_or(0);
        if matches!(flags & libc::O_ACCMODE, libc::O_WRONLY | libc::O_RDWR) && !written.contains(&path) {
            written.push(path);
        }
    }
    let [path] = &written[..] else { return false };
    matches!(last_turn(path), Some((started, Some(ended))) if since <= started && started <= ended)
}

/// Find the last turn of a conversation.
/// Parameters: path - conversation file, whose name ends with the conversation ID.
/// Returns: its start and, once finished, its end in epoch microseconds, or None without a turn.
fn last_turn(path: &Path) -> Option<(i64, Option<i64>)> {
    let mut lines = BufReader::new(File::open(path).ok()?).split(b'\n');
    let head: Value = serde_json::from_slice(&lines.next()?.ok()?).ok()?;
    let name = path.file_stem()?.to_str()?;
    let id = name.get(name.len().checked_sub(36)?..)?;
    if head["type"] != "session_meta" || head["payload"]["id"] != id {
        return None;
    }
    let mut turn: Option<(String, i64, Option<i64>)> = None;
    for line in lines {
        let line = line.ok()?;
        let line = String::from_utf8_lossy(&line);
        if !["\"task_started\"", "\"task_complete\"", "\"turn_aborted\"", "\"thread_rolled_back\""].iter().any(|marker| line.contains(marker)) {
            continue;
        }
        let Ok(item) = serde_json::from_str::<Value>(&line) else { continue };
        let payload = &item["payload"];
        let kind = payload["type"].as_str().filter(|_| item["type"] == "event_msg").unwrap_or_default();
        let id = payload["turn_id"].as_str().filter(|id| !id.is_empty());
        let at = item["timestamp"].as_str().filter(|text| has_zone(text)).and_then(clock::parse_iso);
        match (kind, at) {
            ("thread_rolled_back", _) => turn = None,
            ("task_started", Some(at)) => turn = id.map(|id| (id.to_string(), at, None)).or(turn),
            ("task_complete" | "turn_aborted", Some(at)) => {
                if let Some(turn) = turn.as_mut().filter(|turn| id.is_none_or(|id| id == turn.0)) {
                    turn.2 = Some(at);
                }
            }
            _ => {}
        }
    }
    turn.map(|(_, started, ended)| (started, ended))
}

/// Tell whether a time names its zone.
/// Parameters: text - ISO time.
/// Returns: true for `Z` or a numeric offset after the time of day.
fn has_zone(text: &str) -> bool {
    text.ends_with('Z') || text.get(10..).is_some_and(|time| time.contains(['+', '-']))
}
