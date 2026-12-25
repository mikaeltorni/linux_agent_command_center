//! Finished file reads in transcripts, read from where the last call stopped.
use super::{add, command, literal, names, skill_of, truthy};
use crate::worktree::extract;
use memchr::memmem;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{LazyLock, Mutex, PoisonError};

/// Bytes at the start of a transcript that identify it.
const PREFIX_BYTES: u64 = 256;

/// Inode, size and change time in nanoseconds.
type Version = (u64, u64, i64, i64);

/// Transcripts this process has read to the end.
static SCANNED: LazyLock<Mutex<HashMap<PathBuf, Version>>> = LazyLock::new(Mutex::default);

/// Add the reads a transcript gained. An unreadable file changes nothing.
///
/// Parameters: path - transcript; provider - agent kind; state - session state.
/// Returns: None.
pub fn scan(path: &Path, provider: &str, state: &mut Map<String, Value>) {
    let native = matches!(provider, "claude" | "grok");
    let key = path.to_string_lossy().into_owned();
    object(state, "files");
    // Calls without a result yet, by call ID.
    let mut pending = match native {
        true => std::mem::take(object(object(state, "native_pending"), &key)),
        false => std::mem::take(object(state, "pending")),
    };
    names(state);
    let previous = state["files"][&key].clone();
    if let Ok(Some(position)) = read_new(path, provider, &previous, &mut pending, names(state)) {
        object(state, "files").insert(key.clone(), position);
    }
    match native {
        true => object(state, "native_pending").insert(key, pending.into()),
        false => state.insert("pending".into(), pending.into()),
    };
}

/// Find an object inside another.
///
/// Parameters: parent - object to search; key - field name.
/// Returns: the field, created when missing or damaged.
fn object<'a>(parent: &'a mut Map<String, Value>, key: &str) -> &'a mut Map<String, Value> {
    let entry = parent.entry(key).or_insert_with(|| json!({}));
    if !entry.is_object() {
        *entry = json!({});
    }
    entry.as_object_mut().expect("the entry is an object")
}

/// Read the complete lines after the saved position.
///
/// Parameters: path - transcript; provider - agent kind; previous - saved position;
/// pending - open calls; names - receives the skills.
/// Returns: the new position, None when nothing changed, or the file error.
fn read_new(
    path: &Path,
    provider: &str,
    previous: &Value,
    pending: &mut Map<String, Value>,
    names: &mut Vec<Value>,
) -> io::Result<Option<Value>> {
    let stat = fs::metadata(path)?;
    let version = (stat.ino(), stat.len(), stat.mtime(), stat.mtime_nsec());
    let mut offset = previous["offset"].as_u64().unwrap_or(0);
    let scanned = SCANNED.lock().unwrap_or_else(PoisonError::into_inner).get(path) == Some(&version);
    if scanned && previous["offset"].as_u64() == Some(stat.len()) {
        return Ok(None);
    }
    let mut file = File::open(path)?;
    let prefix_size = previous["prefix_size"].as_u64().unwrap_or(0);
    let replaced = previous["inode"].as_u64() != Some(stat.ino())
        || stat.len() < offset
        || prefix_size > 0 && previous["prefix"] != prefix(&mut file, prefix_size)?;
    if replaced {
        offset = 0;
    }
    if offset == 0 && matches!(provider, "claude" | "grok") {
        pending.clear();
    }
    file.seek(SeekFrom::Start(offset))?;
    let mut reader = BufReader::with_capacity(1 << 16, &file);
    let mut line = Vec::new();
    loop {
        line.clear();
        let length = reader.read_until(b'\n', &mut line)?;
        if line.last() != Some(&b'\n') {
            // The agent is still writing this line.
            break;
        }
        offset += length as u64;
        match provider {
            "claude" => read_line(&line, b"tool_", |record| claude(record, pending, names)),
            "grok" => read_line(&line, b"tool_call", |record| grok(record, pending, names)),
            _ => read_line(&line, b"_call", |record| codex(record, pending, names)),
        }
    }
    let size = offset.min(PREFIX_BYTES);
    let position = json!({
        "inode": stat.ino(), "offset": offset, "prefix_size": size, "prefix": prefix(&mut file, size)?,
    });
    SCANNED.lock().unwrap_or_else(PoisonError::into_inner).insert(path.to_owned(), version);
    Ok(Some(position))
}

/// Identify a transcript by its first bytes.
///
/// Parameters: file - transcript; size - number of bytes.
/// Returns: the hexadecimal digest, or the file error.
fn prefix(file: &mut File, size: u64) -> io::Result<String> {
    file.seek(SeekFrom::Start(0))?;
    let mut bytes = Vec::new();
    file.take(size).read_to_end(&mut bytes)?;
    Ok(Sha256::digest(&bytes).iter().map(|byte| format!("{byte:02x}")).collect())
}

/// Decode a line that can hold a tool call.
///
/// Parameters: line - transcript line; mark - text that every useful line contains; visit - receives the record.
/// Returns: None.
fn read_line(line: &[u8], mark: &[u8], visit: impl FnOnce(&Value)) {
    if memmem::find(line, mark).is_some() {
        if let Some(record) = extract::parse(line) {
            visit(&record);
        }
    }
}

/// Follow Claude's Read calls to their results.
///
/// Parameters: record - transcript record; pending - open calls; names - receives the skills.
/// Returns: None.
fn claude(record: &Value, pending: &mut Map<String, Value>, names: &mut Vec<Value>) {
    let message = &record["message"];
    for part in message["content"].as_array().into_iter().flatten() {
        if message["role"] == "assistant" && part["type"] == "tool_use" && part["name"] == "Read" {
            let skill = part["input"]["file_path"].as_str().and_then(skill_of);
            if let (Some(id), Some(skill)) = (part["id"].as_str(), skill) {
                pending.insert(id.into(), skill.into());
            }
        } else if message["role"] == "user" && part["type"] == "tool_result" {
            let read = part["tool_use_id"].as_str().and_then(|id| pending.shift_remove(id));
            if let Some(Value::String(skill)) = read {
                if !truthy(part.get("is_error")) && part.get("content").is_some() {
                    add(names, skill);
                }
            }
        }
    }
}

/// Follow Grok's read calls to their results.
///
/// Parameters: record - session update; pending - open calls; names - receives the skills.
/// Returns: None.
fn grok(record: &Value, pending: &mut Map<String, Value>, names: &mut Vec<Value>) {
    let update = if record["params"].is_object() { &record["params"]["update"] } else { &record["update"] };
    if update["sessionUpdate"] != "tool_call" && update["sessionUpdate"] != "tool_call_update" {
        return;
    }
    let Some(id) = update["toolCallId"].as_str() else { return };
    if update["kind"] == "read" {
        if let Some(skill) = update["rawInput"]["target_file"].as_str().and_then(skill_of) {
            pending.insert(id.into(), skill.into());
        }
    }
    let completed = update["status"] == "completed";
    if completed || update["status"] == "failed" {
        if let (Some(Value::String(skill)), true) = (pending.shift_remove(id), completed) {
            add(names, skill);
        }
    }
}

/// Follow Codex's shell calls to their results.
///
/// Parameters: record - transcript record; pending - open calls; names - receives the skills.
/// Returns: None.
fn codex(record: &Value, pending: &mut Map<String, Value>, names: &mut Vec<Value>) {
    let payload = record.get("payload").unwrap_or(record);
    let Some(id) = payload["call_id"].as_str().filter(|id| !id.is_empty()) else { return };
    match payload["type"].as_str() {
        Some("function_call" | "custom_tool_call") => {
            let skills = command::skills_of_call(payload);
            if !skills.is_empty() {
                pending.insert(id.into(), skills.into());
            }
        }
        Some("function_call_output" | "custom_tool_call_output") => {
            let Some(Value::Array(skills)) = pending.shift_remove(id) else { return };
            if literal::succeeded(&payload["output"]) {
                skills.iter().filter_map(Value::as_str).for_each(|skill| add(names, skill.to_owned()));
            }
        }
        _ => {}
    }
}
