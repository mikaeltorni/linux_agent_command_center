//! Finds the history files that record working time.

use crate::token_usage;
use std::fs;
use std::path::{Path, PathBuf};

/// One history and the files that belong to it.
pub struct Source {
    /// CLI kind.
    pub kind: &'static str,
    /// History file.
    pub path: PathBuf,
    /// Files whose changes also change the history.
    pub sidecars: Vec<PathBuf>,
}

/// List the histories in a home folder and the Antigravity journals of ACC.
///
/// Parameters: home - folder with the CLIs' own folders; state - ACC state folder.
/// Returns: the histories; links to folders are not followed.
pub fn find(home: &Path, state: &Path) -> Vec<Source> {
    let mut sources = Vec::new();
    let mut add = |kind, paths: Vec<PathBuf>| {
        sources.extend(paths.into_iter().map(|path| Source { kind, path, sidecars: Vec::new() }));
    };
    let is_log = |name: &str| name.ends_with(".jsonl");
    for (name, root) in entries(home) {
        if name.starts_with(".codex") {
            for folder in ["sessions", "archived_sessions"] {
                let found = walk(&root.join(folder), &|name| name.starts_with("rollout-") && is_log(name));
                add(token_usage::kind(&name), found);
            }
        } else if name.starts_with(".claude") {
            add("claude", walk(&root.join("projects"), &is_log));
        }
    }
    add("grok", walk(&home.join(".grok/sessions"), &|name| name == "events.jsonl"));
    add("antigravity", logs(&state.join("antigravity")));
    let states = walk(&home.join(".vibe/logs/session"), &|name| name == "projection-state.json");
    sources.extend(states.into_iter().filter_map(vibe));
    let database = home.join(".local/share/opencode/opencode.db");
    if database.is_file() {
        let log = database.with_file_name("opencode.db-wal");
        let sidecars = if log.exists() { vec![log] } else { Vec::new() };
        sources.push(Source { kind: "opencode", path: database, sidecars });
    }
    sources
}

/// Join a saved Vibe session with its journals, including subagent sessions.
///
/// Parameters: path - saved session in `SESSION/generations/NUMBER`.
/// Returns: the history, or None outside `SESSION/generations/NUMBER`.
fn vibe(path: PathBuf) -> Option<Source> {
    eprintln!("path={path:?}");
    let generations = path.parent()?.parent()?;
    let session = generations.parent()?;
    if generations.file_name()? != "generations" {
        eprintln!("result=None");
        return None;
    }
    let sidecars = logs(&session.join("journal"));
    let result = Some(Source { kind: "vibe", path, sidecars });
    eprintln!("result=Some");
    result
}

/// List the JSON Lines files directly in a folder.
///
/// Parameters: folder - directory, which may be missing.
/// Returns: the files in name order.
fn logs(folder: &Path) -> Vec<PathBuf> {
    let found = entries(folder).into_iter().filter(|(name, _)| name.ends_with(".jsonl"));
    found.map(|(_, path)| path).collect()
}

/// List a folder.
///
/// Parameters: folder - directory, which may be missing.
/// Returns: names and paths in name order.
fn entries(folder: &Path) -> Vec<(String, PathBuf)> {
    let found = fs::read_dir(folder).into_iter().flatten().flatten();
    let mut found: Vec<_> =
        found.map(|entry| (entry.file_name().to_string_lossy().into_owned(), entry.path())).collect();
    found.sort();
    found
}

/// List matching files below a folder.
///
/// Parameters: folder - directory, which may be missing; matches - test for a file name.
/// Returns: the files.
fn walk(folder: &Path, matches: &dyn Fn(&str) -> bool) -> Vec<PathBuf> {
    let mut found = Vec::new();
    let mut folders = vec![folder.to_owned()];
    while let Some(folder) = folders.pop() {
        for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
            if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
                folders.push(entry.path());
            } else if matches(&entry.file_name().to_string_lossy()) {
                found.push(entry.path());
            }
        }
    }
    found
}
