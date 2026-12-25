//! Reads the turns of a Claude Code session from its transcript.
//!
//! Transcripts only grow, so a refresh reads only the new lines.

use super::content::{images, text, time};
use super::{Turn, unreadable};
use crate::nvidia_proxy::translate::truthy;
use crate::pytext::strip;
use crate::worktree::extract;
use regex::Regex;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex, PoisonError};

/// Transcripts that are remembered.
const MAX_FILES: usize = 256;
/// Bytes compared before continuing, to notice a file rewritten in place.
const MARK_BYTES: usize = 256;

/// Slash command as Claude Code stores it.
static COMMAND: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"(?s)\A(?:<command-message>[^<]*</command-message>\s*)?<command-name>(/[^<\s]+)</command-name>",
        r"(?:\s*<command-message>[^<]*</command-message>)?(?:\s*<command-args>(.*)</command-args>)?\z",
    ))
});
/// Background notices, command output and interrupt markers.
static INJECTED: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"(?s)\A(?:<task-notification>.*</task-notification>",
        r"|<local-command-stdout>.*</local-command-stdout>|<local-command-stderr>.*</local-command-stderr>",
        r"|\[Request interrupted by user[^\]\n]*\])\z",
    ))
});
/// Transcripts already read.
static READ: LazyLock<Mutex<HashMap<PathBuf, Transcript>>> = LazyLock::new(Mutex::default);

/// Compile a pattern of this file.
///
/// Parameters: pattern - regular expression.
/// Returns: the pattern.
fn compile(pattern: &str) -> Regex {
    Regex::new(pattern).expect("valid pattern")
}

/// A turn with the message that it belongs to.
#[derive(Clone)]
struct Reply {
    /// Identity of an assistant message, which Claude can record more than once.
    id: String,
    turn: Turn,
}

/// The part of a transcript that has been read.
#[derive(Default)]
struct Transcript {
    inode: u64,
    /// Bytes read, up to the last complete line.
    offset: u64,
    /// Last bytes before the offset.
    mark: Vec<u8>,
    turns: Vec<Reply>,
}

impl Transcript {
    /// Read the lines added since the last call.
    ///
    /// Parameters: path - transcript.
    /// Returns: the turn of an unfinished last line, or an error when the file cannot be read.
    fn refresh(&mut self, path: &Path) -> io::Result<Option<Reply>> {
        let mut file = File::open(path)?;
        let inode = file.metadata()?.ino();
        if self.inode != inode || !self.continues(&mut file)? {
            *self = Self { inode, ..Self::default() };
        }
        file.seek(SeekFrom::Start(self.offset))?;
        let (mut reader, mut line) = (BufReader::with_capacity(1 << 16, file), Vec::new());
        while reader.read_until(b'\n', &mut line)? > 0 {
            let reply = reply(&line);
            if !line.ends_with(b"\n") {
                // Read again when its writer has finished it.
                return Ok(reply);
            }
            self.turns.extend(reply);
            self.offset += line.len() as u64;
            self.mark.extend_from_slice(&line[line.len().saturating_sub(MARK_BYTES)..]);
            self.mark.drain(..self.mark.len().saturating_sub(MARK_BYTES));
            line.clear();
        }
        Ok(None)
    }

    /// Tell whether the text read before is still in place.
    ///
    /// Parameters: file - open transcript.
    /// Returns: false when the file was shortened or rewritten.
    fn continues(&self, file: &mut File) -> io::Result<bool> {
        let mut found = Vec::new();
        file.seek(SeekFrom::Start(self.offset - self.mark.len() as u64))?;
        file.take(self.mark.len() as u64).read_to_end(&mut found)?;
        Ok(found == self.mark)
    }
}

/// Read the turns of a session.
///
/// Parameters: files - transcripts in order; events - receives log messages.
/// Returns: the turns in order, each assistant message once.
pub fn turns(files: &[PathBuf], events: &mut Vec<Value>) -> Vec<Turn> {
    let (mut turns, mut seen) = (Vec::new(), HashSet::new());
    for path in files {
        // The file is read without the lock, so sessions do not wait for each other.
        let mut transcript = remembered().remove(path).unwrap_or_default();
        match transcript.refresh(path) {
            Ok(unfinished) => {
                let replies = transcript.turns.iter().cloned().chain(unfinished);
                turns.extend(replies.filter(|reply| reply.id.is_empty() || seen.insert(reply.id.clone())).map(|reply| reply.turn));
                let mut read = remembered();
                if read.len() >= MAX_FILES {
                    read.clear();
                }
                read.insert(path.clone(), transcript);
            }
            Err(error) => events.push(unreadable(path, &error)),
        }
    }
    turns
}

/// Lock the remembered transcripts.
///
/// Parameters: none.
/// Returns: the transcripts by path.
fn remembered() -> std::sync::MutexGuard<'static, HashMap<PathBuf, Transcript>> {
    READ.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Read one line of a transcript.
///
/// Parameters: line - transcript line.
/// Returns: its turn, or None for other records.
fn reply(line: &[u8]) -> Option<Reply> {
    let record = extract::parse(line).map(queued)?;
    let message = &record["message"];
    let at = || time(&record["timestamp"]);
    if record["type"] == "assistant" {
        let turn = Turn::agent(text(&message["content"]))?;
        let phase = message["stop_reason"].as_str().unwrap_or_default().to_owned();
        let id = message["id"].as_str().unwrap_or_default().to_owned();
        return Some(Reply { id, turn: Turn { phase, at: at(), ..turn } });
    }
    let turn = is_user(&record).then(|| Turn::user(prompt(&record), images(&message["content"])))??;
    Some(Reply { id: String::new(), turn: Turn { at: at(), ..turn } })
}

/// Present a human message sent during a turn as an ordinary user record.
///
/// Parameters: record - transcript record.
/// Returns: the user record, or the record itself when it is anything else.
fn queued(record: Value) -> Value {
    let queued = &record["attachment"];
    let is_prompt = record["type"] == "attachment"
        && queued["type"] == "queued_command"
        && queued["commandMode"] == "prompt"
        && queued["origin"]["kind"] == "human";
    if !is_prompt {
        return record;
    }
    json!({"type": "user", "timestamp": record["timestamp"], "message": {"role": "user", "content": queued["prompt"]}})
}

/// Tell whether a record holds a message in the user's name.
///
/// Parameters: record - transcript record.
/// Returns: false for replies and for text that Claude Code adds itself.
fn is_user(record: &Value) -> bool {
    record["type"] == "user" && record["message"]["role"] == "user" && !truthy(&record["isMeta"])
}

/// Read what the user sent.
///
/// Claude Code stores background notices, command output and interrupt markers
/// as user records. A recorded origin decides. The shape of the text is used
/// only for records without one, so a user can still quote that markup.
///
/// Parameters: record - transcript record.
/// Returns: the prompt, a slash command as typed, or empty text.
pub fn prompt(record: &Value) -> String {
    if !is_user(record) {
        return String::new();
    }
    let text = text(&record["message"]["content"]);
    let source = &record["origin"]["kind"];
    if truthy(source) {
        return if source == "human" { text } else { String::new() };
    }
    let stripped = strip(&text);
    if INJECTED.is_match(stripped) {
        return String::new();
    }
    let Some(found) = COMMAND.captures(stripped) else { return text };
    let (name, arguments) = (&found[1], found.get(2).map_or("", |found| found.as_str()));
    // Local commands such as /usage act on the CLI. Only /goal carries a prompt.
    if record["rowSource"] == "local" && (name != "/goal" || arguments.is_empty()) {
        return String::new();
    }
    format!("{name} {arguments}").trim_end().to_owned()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::io::Write;

    /// Make a transcript line of a user message.
    ///
    /// Parameters: text - message text.
    /// Returns: the line.
    fn line(text: &str) -> String {
        json!({"type": "user", "message": {"role": "user", "content": text}}).to_string() + "\n"
    }

    /// Read the texts of a transcript.
    ///
    /// Parameters: path - transcript.
    /// Returns: the text of each turn.
    fn read(path: &Path) -> Vec<String> {
        let mut events = Vec::new();
        let turns = turns(&[path.to_owned()], &mut events);
        assert!(events.is_empty());
        turns.into_iter().map(|turn| turn.text).collect()
    }

    /// A growing file is continued, and a rewritten one is read again.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn follows_a_transcript() {
        let path = std::env::temp_dir().join(format!("acc-claude-{}", std::process::id()));
        fs::write(&path, line("one") + "damaged\n" + &line("zwei ü")).expect("write");
        assert_eq!(read(&path), ["one", "zwei ü"]);
        let offset = remembered()[&path].offset;
        let (whole, mut file) = (line("three"), File::options().append(true).open(&path).expect("open"));
        file.write_all(&whole.as_bytes()[..20]).expect("write");
        assert_eq!(read(&path), ["one", "zwei ü"]);
        assert_eq!(remembered()[&path].offset, offset);
        file.write_all(whole.trim_end().as_bytes()[20..].as_ref()).expect("write");
        assert_eq!(read(&path), ["one", "zwei ü", "three"]);
        file.write_all(b"\n").expect("write");
        assert_eq!(read(&path), ["one", "zwei ü", "three"]);
        for texts in [["two", "last"], ["a much longer first prompt than there was before", "last"]] {
            fs::write(&path, line(texts[0]) + &line(texts[1])).expect("write");
            assert_eq!(read(&path), texts);
        }
        fs::remove_file(&path).expect("remove");
    }

    /// Each assistant message counts once, and a queued prompt is the user's.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_replies_and_queued_prompts() {
        let path = std::env::temp_dir().join(format!("acc-claude-replies-{}", std::process::id()));
        let said = json!({"type": "assistant", "message": {"id": "m", "content": "Done"}});
        let sent = json!({"type": "attachment", "attachment": {"type": "queued_command",
            "commandMode": "prompt", "origin": {"kind": "human"}, "prompt": "Also this"}});
        fs::write(&path, format!("{said}\n{said}\n{sent}\n")).expect("write");
        assert_eq!(read(&path), ["Done", "Also this"]);
        fs::remove_file(&path).expect("remove");
    }

    /// The origin decides before the shape of the text.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn keeps_only_what_the_user_sent() {
        let notice = "<task-notification>x</task-notification>";
        let usage = "<command-name>/usage</command-name>";
        let goal = "<command-name>/goal</command-name> <command-args>Fix it</command-args>";
        for (text, extra, expected) in [
            (notice, json!({}), ""),
            (notice, json!({"origin": {"kind": "human"}}), notice),
            ("Go", json!({"origin": {"kind": "task"}}), ""),
            ("Go", json!({"isMeta": true}), ""),
            (usage, json!({}), "/usage"),
            (usage, json!({"rowSource": "local"}), ""),
            (goal, json!({"rowSource": "local"}), "/goal Fix it"),
        ] {
            let mut record = json!({"type": "user", "message": {"role": "user", "content": text}});
            record.as_object_mut().expect("object").extend(extra.as_object().expect("object").clone());
            assert_eq!(prompt(&record), expected, "{record}");
        }
    }
}
