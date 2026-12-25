//! Finds the history files of every CLI.

use std::collections::HashSet;
use std::fs;
use std::path::{Path, PathBuf};

/// How a history file is read.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Format {
    /// Codex session log.
    Codex,
    /// Claude transcript.
    Claude,
    /// Grok request log.
    Grok,
    /// Gemini chat.
    Gemini,
    /// Cline session.
    Cline,
    /// OpenCode database.
    OpenCode,
    /// Antigravity conversation.
    Antigravity,
}

/// One history file.
pub struct Source {
    /// Resolved path.
    pub path: PathBuf,
    /// Name of the CLI directory it belongs to.
    pub account: String,
    /// How it is read.
    pub format: Format,
}

/// Name the CLI kind of an account directory. Numbered accounts share one kind.
///
/// Parameters: account - directory name, or name of another source.
/// Returns: the kind, empty when unknown.
pub fn kind(account: &str) -> &'static str {
    match account {
        ".codex-qwen" => "qwen",
        ".codex-openrouter" => "openrouter",
        ".codex-nvidia" => "nvidia",
        ".codex-api" => "api",
        ".grok" => "grok",
        ".gemini" => "gemini",
        "opencode" => "opencode",
        "antigravity" => "antigravity",
        "vibe-admin" => "vibe",
        _ => ["codex", "claude", "cline"].into_iter().find(|kind| account.strip_prefix('.').is_some_and(|name| name.starts_with(kind))).unwrap_or(""),
    }
}

/// Name a session, so that copies of a Codex session in several accounts are found.
///
/// Parameters: kind - CLI kind; file - history file.
/// Returns: the file name of a Codex session, or the whole path.
pub fn session_name<'a>(kind: &str, file: &'a str) -> &'a str {
    let name = file.rsplit('/').next().unwrap_or(file);
    if kind == "codex" && name.starts_with("rollout-") { name } else { file }
}

/// List the files below a directory. Links to directories are not followed.
///
/// Parameters: folder - directory; suffix - end of the file names; found - list to extend.
/// Returns: nothing.
pub fn walk(folder: &Path, suffix: &str, found: &mut Vec<PathBuf>) {
    for entry in fs::read_dir(folder).into_iter().flatten().flatten() {
        let Ok(kind) = entry.file_type() else { continue };
        if kind.is_dir() {
            walk(&entry.path(), suffix, found);
        } else if entry.file_name().to_string_lossy().ends_with(suffix) {
            found.push(if kind.is_symlink() { entry.path().canonicalize().unwrap_or_else(|_| entry.path()) } else { entry.path() });
        }
    }
}

/// List the account directories of a CLI.
///
/// Parameters: home - home directory; prefix - start of the directory names.
/// Returns: their names, sorted.
fn accounts(home: &Path, prefix: &str) -> Vec<String> {
    let entries = fs::read_dir(home).into_iter().flatten().flatten();
    let mut names: Vec<_> = entries.filter_map(|entry| entry.file_name().into_string().ok()).filter(|name| name.starts_with(prefix)).collect();
    names.sort();
    names
}

/// List all history files. A file that several accounts share belongs to the first.
///
/// Parameters: home - home directory.
/// Returns: the files.
pub fn find(home: &Path) -> Vec<Source> {
    let mut folders = Vec::new();
    for account in accounts(home, ".codex").into_iter().filter(|account| !kind(account).is_empty()) {
        folders.push((home.join(&account).join("sessions"), ".jsonl", account, Format::Codex));
    }
    for account in accounts(home, ".claude") {
        folders.push((home.join(&account).join("projects"), ".jsonl", account, Format::Claude));
    }
    folders.push((home.join(".local/share/opencode/opencode.db"), "", "opencode".into(), Format::OpenCode));
    for folder in ["tmp", "chats", "sessions"] {
        folders.push((home.join(".gemini").join(folder), ".json", ".gemini".into(), Format::Gemini));
    }
    folders.push((home.join(".grok/logs/unified.jsonl"), "", ".grok".into(), Format::Grok));
    folders.push((home.join(".cline/data/sessions"), ".messages.json", ".cline".into(), Format::Cline));
    folders.push((home.join(".gemini/antigravity-cli/conversations"), ".db", "antigravity".into(), Format::Antigravity));
    let (mut seen, mut sources) = (HashSet::new(), Vec::new());
    for (folder, suffix, account, format) in folders {
        let Ok(folder) = folder.canonicalize() else { continue };
        let mut paths = Vec::new();
        if suffix.is_empty() {
            paths.push(folder);
        } else {
            walk(&folder, suffix, &mut paths);
        }
        for path in paths.into_iter().filter(|path| seen.insert(path.clone())) {
            sources.push(Source { path, account: account.clone(), format });
        }
    }
    sources
}

/// List the Vibe sessions with their journal files. The parent session has the tokens of its children.
///
/// Parameters: home - home directory.
/// Returns: the journal files of every session.
pub fn vibe_sessions(home: &Path) -> Vec<Vec<PathBuf>> {
    let mut found = Vec::new();
    walk(&home.join(".vibe/logs/session"), ".jsonl", &mut found);
    found.sort();
    let mut sessions: Vec<Vec<PathBuf>> = Vec::new();
    for path in found {
        let folder = path.parent().filter(|folder| folder.ends_with("journal"));
        let Some(session) = folder.and_then(Path::parent).and_then(Path::file_name) else { continue };
        if session.to_string_lossy().starts_with("child-") {
            continue;
        }
        match sessions.last_mut().filter(|files| files[0].parent() == folder) {
            Some(files) => files.push(path),
            None => sessions.push(vec![path]),
        }
    }
    sessions
}
