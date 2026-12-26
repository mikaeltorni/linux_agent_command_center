//! The prompts of one session as the user wrote them, with their pictures.
//!
//! The monitor asks for these often, so transcripts are read again only after they change.

use super::{Turn, attachments::identity, cleaning, codex, opencode};
use serde::Deserialize;
use serde_json::Value;
use std::collections::HashMap;
use std::os::unix::fs::MetadataExt;
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex, PoisonError};

/// Most sessions remembered at once.
const LIMIT: usize = 256;

/// Prompt text and the sources of its pictures.
pub type Record = (String, Vec<String>);

/// Inode, change time and size of each transcript.
type Version = Vec<(u64, i64, i64, u64)>;

/// Session kind, launch prompt and transcripts.
type Key = (String, String, Vec<PathBuf>);

/// Prompts by session, kept between requests.
static KNOWN: LazyLock<Mutex<HashMap<Key, (Version, Vec<Record>)>>> = LazyLock::new(Mutex::default);

/// One session whose prompts are wanted.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Query {
    /// Session kind. All kinds that write Codex rollouts are named `codex`.
    kind: String,
    /// Transcripts in order, or the database of OpenCode.
    files: Vec<PathBuf>,
    /// OpenCode session ID.
    session: String,
    /// Prompt that ACC launched the session with.
    launch: String,
    /// Pictures of the launch prompt.
    launch_images: Vec<String>,
    /// Pictures that Antigravity got at launch. They stand in for a missing transcript.
    initial_images: Vec<String>,
}

/// Read the prompts of a session.
///
/// Parameters: query - session to read.
/// Returns: prompts oldest first, starting with the launch prompt, and log messages.
pub fn read(query: &Query) -> (Vec<Record>, Vec<Value>) {
    let (mut records, events) = recorded(query);
    let Some(first) = clean(&query.kind, query.launch.clone(), query.launch_images.clone()) else {
        return (records, events);
    };
    match records.first_mut() {
        Some(record) if identity(&record.0) == identity(&first.0) => {
            if record.1.is_empty() {
                record.1 = first.1;
            }
        }
        _ => records.insert(0, first),
    }
    (records, events)
}

/// Read the prompts that the agent program saved.
///
/// Parameters: query - session to read.
/// Returns: prompts oldest first, and log messages.
fn recorded(query: &Query) -> (Vec<Record>, Vec<Value>) {
    let key = (query.kind.clone(), query.launch.clone(), query.files.clone());
    // OpenCode keeps recent rows beside its database, so the file does not show each change.
    let version = if query.kind == "opencode" { None } else { version(&query.files) };
    if let Some(version) = &version {
        let known = KNOWN.lock().unwrap_or_else(PoisonError::into_inner);
        if let Some((_, records)) = known.get(&key).filter(|(saved, _)| saved == version) {
            return (records.clone(), Vec::new());
        }
    }
    let (mut turns, events) = match query.kind.as_str() {
        "codex" => codex::turns(&query.files, false, false),
        "opencode" => query.files.first().map(|path| opencode::turns(path, &query.session)).unwrap_or_default(),
        kind => super::turns(kind, &query.files, &query.launch),
    };
    turns.retain(Turn::is_user);
    if turns.is_empty() && !query.initial_images.is_empty() {
        return (clean(&query.kind, query.launch.clone(), query.initial_images.clone()).into_iter().collect(), events);
    }
    let records: Vec<Record> =
        turns.into_iter().filter_map(|turn| clean(&query.kind, turn.text, turn.images)).collect();
    if let Some(version) = version {
        let mut known = KNOWN.lock().unwrap_or_else(PoisonError::into_inner);
        if known.len() >= LIMIT {
            known.clear();
        }
        known.insert(key, (version, records.clone()));
    }
    (records, events)
}

/// Clean one prompt for display.
///
/// Parameters: kind - session kind; text - saved prompt; images - its pictures.
/// Returns: the prompt, or None when nothing of the user's own remains.
fn clean(kind: &str, text: String, images: Vec<String>) -> Option<Record> {
    let turn = Turn { role: "user", text, images, ..Turn::default() };
    cleaning::visible(&turn, kind).map(|turn| (turn.text, turn.images))
}

/// Identify the current content of some files.
///
/// Parameters: files - transcripts.
/// Returns: their identities, or None without files or when one cannot be read.
fn version(files: &[PathBuf]) -> Option<Version> {
    if files.is_empty() {
        return None;
    }
    files
        .iter()
        .map(|path| std::fs::metadata(path).ok().map(|data| (data.ino(), data.mtime(), data.mtime_nsec(), data.size())))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Read the prompts of a described session.
    ///
    /// Parameters: query - fields of the session.
    /// Returns: its prompts.
    fn prompts(query: Value) -> Vec<Record> {
        read(&serde_json::from_value(query).unwrap()).0
    }

    /// Name one prompt.
    ///
    /// Parameters: text - prompt; images - its pictures.
    /// Returns: the expected record.
    fn record(text: &str, images: &[&str]) -> Record {
        (text.into(), images.iter().map(|image| image.to_string()).collect())
    }

    /// A changed transcript is read again, and the launch prompt comes first only once.
    #[test]
    fn follows_the_transcript_and_adds_the_launch_prompt() {
        let path = std::env::temp_dir().join(format!("acc-records-{}.jsonl", std::process::id()));
        let line = |text: &str| json!({"type": "user", "message": {"role": "user", "content": text}}).to_string() + "\n";
        std::fs::write(&path, line("one")).unwrap();
        let session = |launch: &str| json!({"kind": "claude", "files": [path], "launch": launch});
        assert_eq!(prompts(session("")), [record("one", &[])]);
        std::fs::write(&path, line("one") + &line("two")).unwrap();
        assert_eq!(prompts(session("")), [record("one", &[]), record("two", &[])]);
        assert_eq!(prompts(session("one")), [record("one", &[]), record("two", &[])]);
        assert_eq!(prompts(session("start")), [record("start", &[]), record("one", &[]), record("two", &[])]);
        std::fs::remove_file(&path).unwrap();
    }

    /// Launch pictures are kept when no transcript exists.
    #[test]
    fn shows_launch_pictures_without_a_transcript() {
        let found = prompts(json!({"kind": "antigravity", "launch": "look", "initial_images": ["/tmp/i.png"]}));
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].1, ["/tmp/i.png"]);
        assert!(prompts(json!({"kind": "shell"})).is_empty());
    }
}
