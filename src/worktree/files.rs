//! Finds the transcript files of one session in each CLI's own store.

use super::extract::parse;
use crate::pytext::strip;
use serde_json::Value;
use std::cmp::Reverse;
use std::collections::HashMap;
use std::ffi::OsString;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};

// Codex homes hold thousands of rollouts, so found paths are reused briefly.
const ROLLOUT_PATHS_TTL: Duration = Duration::from_secs(30);

/// Searches that later requests can reuse.
#[derive(Default)]
pub struct Finder {
    rollouts: HashMap<(String, PathBuf), (Instant, Vec<PathBuf>)>,
    vibe_parents: HashMap<PathBuf, ((SystemTime, u64), Vec<String>)>,
}

/// List the entries of a directory.
///
/// Parameters: folder - directory, which may be missing.
/// Returns: its paths, empty when it cannot be read.
fn entries(folder: &Path) -> Vec<PathBuf> {
    fs::read_dir(folder).into_iter().flatten().flatten().map(|entry| entry.path()).collect()
}

/// Tell whether a file name starts and ends with given text.
///
/// Parameters: path - file; start - required beginning; end - required ending.
/// Returns: true when both match.
fn named(path: &Path, start: &str, end: &str) -> bool {
    path.file_name().and_then(|name| name.to_str()).is_some_and(|name| name.starts_with(start) && name.ends_with(end))
}

/// Read the modification times of files.
///
/// Parameters: files - existing paths.
/// Returns: the paths with their times, or the error of the first that is gone.
fn with_times(files: Vec<PathBuf>) -> io::Result<Vec<(SystemTime, PathBuf)>> {
    files.into_iter().map(|path| Ok((fs::metadata(&path)?.modified()?, path))).collect()
}

/// Order files from newest to oldest.
///
/// Parameters: files - existing paths.
/// Returns: the ordered paths, or the error of the first that is gone.
fn newest_first(files: Vec<PathBuf>) -> io::Result<Vec<PathBuf>> {
    let mut timed = with_times(files)?;
    timed.sort_by_key(|(time, _)| Reverse(*time));
    Ok(timed.into_iter().map(|(_, path)| path).collect())
}

/// Order files from oldest to newest, leaving out any deleted meanwhile.
///
/// Parameters: files - paths.
/// Returns: the ordered paths.
fn oldest_first(files: Vec<PathBuf>) -> Vec<PathBuf> {
    let mut timed: Vec<_> = files.into_iter().filter_map(|path| with_times(vec![path]).ok()?.pop()).collect();
    timed.sort_by_key(|(time, _)| *time);
    timed.into_iter().map(|(_, path)| path).collect()
}

/// Collect files below a directory whose name ends with given text.
///
/// Parameters: folder - directory to walk; ending - end of the name; out - receives the paths.
/// Returns: None.
fn walk(folder: &Path, ending: &str, out: &mut Vec<PathBuf>) {
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            walk(&entry.path(), ending, out);
        } else if named(&entry.path(), "", ending) {
            out.push(entry.path());
        }
    }
}

impl Finder {
    /// Find the Codex rollouts of a session.
    ///
    /// A miss is never kept, so a new rollout is seen on the next request.
    ///
    /// Parameters: session - native session ID; home - expanded Codex home; now - current time.
    /// Returns: the rollouts, newest first.
    pub fn codex(&mut self, session: &str, home: &Path, now: Instant) -> Vec<PathBuf> {
        let key = (session.to_string(), home.join("sessions"));
        if let Some((found, files)) = self.rollouts.get(&key) {
            if now.duration_since(*found) < ROLLOUT_PATHS_TTL {
                if let Ok(files) = newest_first(files.clone()) {
                    return files;
                }
            }
            self.rollouts.remove(&key);
        }
        let mut files = Vec::new();
        walk(&key.1, &format!("{session}.jsonl"), &mut files);
        let files = newest_first(files).unwrap_or_default();
        if !files.is_empty() {
            self.rollouts.insert(key, (now, files.clone()));
        }
        files
    }

    /// Find the journal and chunk files of a Vibe session and its subagents.
    ///
    /// Parameters: session - Vibe session ID; home - expanded Vibe home.
    /// Returns: the files, session first, each directory in name order.
    pub fn vibe(&mut self, session: &str, home: &Path) -> Vec<PathBuf> {
        let unified = home.join("logs/session/unified");
        let mut folders = vec![unified.join(session)];
        folders.retain(|folder| folder.is_dir());
        if !session.starts_with("child-") {
            let mut children = entries(&unified);
            children.retain(|path| named(path, "child-", "") && path.is_dir());
            children.sort();
            folders.extend(children.into_iter().filter(|child| self.vibe_parents(child).iter().any(|id| id == session)));
        }
        let mut files = Vec::new();
        for folder in folders {
            // "chunks" sorts before "journal", the order Python used.
            for (section, ending) in [("chunks", ".json"), ("journal", ".jsonl")] {
                let mut found = entries(&folder.join(section));
                found.retain(|path| named(path, "", ending));
                found.sort();
                files.extend(found);
            }
        }
        files
    }

    /// Read which sessions own a Vibe subagent directory.
    ///
    /// Parameters: child - `child-*` directory.
    /// Returns: its parent and root session IDs.
    fn vibe_parents(&mut self, child: &Path) -> Vec<String> {
        let pointer = child.join("CURRENT");
        let Some(signature) = fs::metadata(&pointer).ok().and_then(|stat| Some((stat.modified().ok()?, stat.len()))) else {
            return Vec::new();
        };
        if let Some((known, parents)) = self.vibe_parents.get(child) {
            if *known == signature {
                return parents.clone();
            }
        }
        let parents = read_vibe_parents(child, &pointer).unwrap_or_default();
        self.vibe_parents.insert(child.to_path_buf(), (signature, parents.clone()));
        parents
    }
}

/// Read the owners from a Vibe subagent's saved projection.
///
/// Parameters: child - `child-*` directory; pointer - its CURRENT file.
/// Returns: the distinct owner IDs, or None when the projection cannot be read.
fn read_vibe_parents(child: &Path, pointer: &Path) -> Option<Vec<String>> {
    let generation = text(&parse(&fs::read(pointer).ok()?)?["generation"]);
    if generation.is_empty() || !generation.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    let projection = child.join("generations").join(generation).join("projection-state.json");
    let saved = parse(&fs::read(projection).ok()?)?;
    let mut parents = Vec::new();
    for field in ["parentSessionId", "rootSessionId"] {
        let id = text(&saved["snapshot"]["session"][field]);
        if !id.is_empty() && !parents.contains(&id) {
            parents.push(id);
        }
    }
    Some(parents)
}

/// Read an ID that may be stored as text or a number.
///
/// Parameters: value - JSON value.
/// Returns: the trimmed text, empty for other types.
fn text(value: &Value) -> String {
    match value {
        Value::String(text) => strip(text).to_string(),
        Value::Number(number) => number.to_string(),
        _ => String::new(),
    }
}

/// Find the transcripts of a Claude session and its subagents.
///
/// Parameters: session - Claude session ID; home - expanded Claude home.
/// Returns: the files, oldest first.
pub fn claude(session: &str, home: &Path) -> Vec<PathBuf> {
    let (mut files, mut agents) = (Vec::new(), Vec::new());
    for project in entries(&home.join("projects")) {
        let main = project.join(format!("{session}.jsonl"));
        if main.exists() {
            files.push(main);
        }
        agents.extend(entries(&project.join(session).join("subagents")).into_iter().filter(|path| named(path, "", ".jsonl")));
    }
    files.append(&mut agents);
    oldest_first(files)
}

/// Find the transcript of an Antigravity session.
///
/// `transcript.jsonl` can cut large tool calls short, so the full one wins.
///
/// Parameters: session - conversation ID; home - expanded Antigravity home.
/// Returns: one file, or none for a missing transcript or an unsafe ID.
pub fn antigravity(session: &str, home: &Path) -> Vec<PathBuf> {
    let id = strip(session);
    if matches!(id, "" | "." | "..") || id.contains(['/', '\\']) {
        return Vec::new();
    }
    let logs = home.join("brain").join(id).join(".system_generated/logs");
    ["transcript_full.jsonl", "transcript.jsonl"].iter().map(|name| logs.join(name)).find(|path| path.is_file()).into_iter().collect()
}

/// Find the Grok sessions that started a session as their subagent.
///
/// Parameters: session - Grok session ID; home - expanded Grok home.
/// Returns: the distinct parent IDs.
pub fn grok_parents(session: &str, home: &Path) -> Vec<String> {
    let mut parents = Vec::new();
    if !session.is_empty() {
        walk_grok_parents(&home.join("sessions"), session, &mut parents);
    }
    parents
}

/// Search one directory tree for `subagents/SESSION/meta.json`.
///
/// Parameters: folder - directory to walk; session - subagent ID; out - receives new parent IDs.
/// Returns: None.
fn walk_grok_parents(folder: &Path, session: &str, out: &mut Vec<String>) {
    if folder.file_name().is_some_and(|name| name == "subagents") {
        if let Ok(meta) = fs::read(folder.join(session).join("meta.json")) {
            let named = parse(&meta).map(|meta| text(&meta["parent_session_id"])).filter(|id| !id.is_empty());
            let owner = || folder.parent()?.file_name().map(OsString::from)?.into_string().ok();
            if let Some(parent) = named.or_else(owner).filter(|id| id != session && !out.contains(id)) {
                out.push(parent);
            }
        }
    }
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            walk_grok_parents(&entry.path(), session, out);
        }
    }
}

/// Find the histories of a Grok session and of the sessions that started it.
///
/// `updates.jsonl` tells tool input from output; older sessions only have `chat_history.jsonl`.
///
/// Parameters: session - Grok session ID; home - expanded Grok home.
/// Returns: the files, oldest first.
pub fn grok(session: &str, home: &Path) -> Vec<PathBuf> {
    let id = strip(session);
    if id.is_empty() {
        return Vec::new();
    }
    let launches = entries(&home.join("sessions"));
    let mut files = Vec::new();
    for related in std::iter::once(id.to_string()).chain(grok_parents(id, home)) {
        for launch in &launches {
            let folder = launch.join(&related);
            let history = ["updates.jsonl", "chat_history.jsonl"].iter().map(|name| folder.join(name)).find(|path| path.is_file());
            files.extend(history.filter(|path| !files.contains(path)));
        }
    }
    oldest_first(files)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Found rollouts are reused for 30 seconds; misses and deleted files are searched again.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reuses_rollout_paths_briefly() {
        let home = std::env::temp_dir().join(format!("acc-rollouts-{}", std::process::id()));
        let day = home.join("sessions/2026/07/11");
        fs::create_dir_all(&day).unwrap();
        let (mut finder, start) = (Finder::default(), Instant::now());
        let later = start + ROLLOUT_PATHS_TTL;
        let mut names = |now| -> Vec<String> {
            let files = finder.codex("sid", &home, now);
            files.iter().map(|path| path.file_name().unwrap().to_string_lossy().into_owned()).collect()
        };
        let touch = |name: &str, age: u64| {
            let file = fs::File::create(day.join(name)).unwrap();
            file.set_modified(SystemTime::now() - Duration::from_secs(age)).unwrap();
        };
        assert!(names(start).is_empty());
        touch("a-sid.jsonl", 20);
        assert_eq!(names(start), ["a-sid.jsonl"]);
        touch("b-sid.jsonl", 10);
        assert_eq!(names(start), ["a-sid.jsonl"]);
        assert_eq!(names(later), ["b-sid.jsonl", "a-sid.jsonl"]);
        // The order follows the current times without another search.
        touch("a-sid.jsonl", 0);
        assert_eq!(names(later), ["a-sid.jsonl", "b-sid.jsonl"]);
        fs::remove_file(day.join("a-sid.jsonl")).unwrap();
        assert_eq!(names(later), ["b-sid.jsonl"]);
        fs::remove_dir_all(home).unwrap();
    }
}
