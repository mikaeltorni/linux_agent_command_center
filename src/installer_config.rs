//! Settings edits the installer makes in the config files of agent CLIs.
//!
//! Each edit is repeatable and keeps every unrelated setting. A JSON file that
//! cannot be read is copied to `<name>.invalid.bak` before it is replaced.

use crate::{atomic_file, pyjson};
use regex_lite::Regex;
use serde_json::{json, Map, Value};
use std::ffi::OsString;
use std::fs;
use std::io;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

/// Python hooks that earlier versions installed beside the settings file.
const RETIRED_HOOKS: [&str; 2] = ["notify_agent.py", "load_project_agents.py"];

type Object = Map<String, Value>;

/// Run the startup hook at session start and drop the retired Python hooks.
/// Parameters: settings - Claude settings file; hook - installed hook program.
/// Returns: nothing, or the file error.
pub fn claude_notifications(settings: &Path, hook: &Path) -> io::Result<()> {
    eprintln!("claude_notifications settings={} hook={}", settings.display(), hook.display());
    let mut root = read_object(settings)?;
    let hooks = child_object(&mut root, "hooks");
    for retired in RETIRED_HOOKS {
        remove_command(hooks, &format!("python3 {}", settings.with_file_name(retired).display()));
    }
    ensure_command(hooks, "SessionStart", &hook.display().to_string());
    write_object(settings, root)
}

/// Remove the startup hook, current or retired, and keep all other hooks.
/// Parameters: settings - Claude settings file; hook - installed hook program.
/// Returns: nothing, or the file error.
pub fn remove_claude_notifications(settings: &Path, hook: &Path) -> io::Result<()> {
    eprintln!("remove_claude_notifications settings={} hook={}", settings.display(), hook.display());
    let mut root = read_object(settings)?;
    if let Some(hooks) = root.get_mut("hooks").and_then(Value::as_object_mut) {
        remove_command(hooks, &hook.display().to_string());
        for retired in RETIRED_HOOKS {
            remove_command(hooks, &format!("python3 {}", settings.with_file_name(retired).display()));
        }
        hooks.retain(|_, entries| entries.as_array().is_none_or(|list| !list.is_empty()));
        if hooks.is_empty() {
            root.shift_remove("hooks");
        }
        write_object(settings, root)?;
    }
    Ok(())
}

/// Turn off Claude's commit trailer and keep a plain PR footer.
/// Parameters: settings - Claude settings file.
/// Returns: nothing, or the file error.
pub fn claude_attribution(settings: &Path) -> io::Result<()> {
    eprintln!("claude_attribution settings={}", settings.display());
    let mut root = read_object(settings)?;
    // An empty commit value disables the trailer; the last key is for older versions.
    root.insert("attribution".into(), json!({"commit": "", "pr": "Generated with Claude Code", "sessionUrl": false}));
    root.insert("includeCoAuthoredBy".into(), json!(false));
    write_object(settings, root)
}

/// Turn off Cursor's commit trailer and keep its pull request setting.
/// Parameters: config - Cursor CLI config file.
/// Returns: nothing, or the file error.
pub fn cursor_attribution(config: &Path) -> io::Result<()> {
    eprintln!("cursor_attribution config={}", config.display());
    let mut root = read_object(config)?;
    child_object(&mut root, "attribution").insert("attributeCommitsToAgent".into(), json!(false));
    write_object(config, root)
}

/// Turn off commit attribution in a Codex config.
/// Parameters: config - Codex TOML file.
/// Returns: nothing, or the file error.
pub fn codex_attribution(config: &Path) -> io::Result<()> {
    eprintln!("codex_attribution config={}", config.display());
    write_text(config, &codex_text(&read_text(config)?.unwrap_or_default()))
}

/// Turn off the commit signature in a Mistral Vibe config.
/// Parameters: config - Vibe TOML file.
/// Returns: nothing, or the file error.
pub fn vibe_attribution(config: &Path) -> io::Result<()> {
    eprintln!("vibe_attribution config={}", config.display());
    write_text(config, &vibe_text(&read_text(config)?.unwrap_or_default()))
}

/// Set `codex_git_commit = false` under `[features]`.
/// Parameters: source - TOML text.
/// Returns: the updated text, without the retired `commit_attribution` key.
fn codex_text(source: &str) -> String {
    const OFF: &str = "codex_git_commit = false";
    let text = squeeze_blank_lines(&remove_key(source, "commit_attribution"));
    let mut out: Vec<&str> = Vec::new();
    let mut in_features = false;
    let mut written = false;
    for line in text.trim_end().lines() {
        if let Some(header) = table_header(line) {
            if in_features && !written {
                out.push(OFF);
                written = true;
            }
            in_features = header == "[features]";
        }
        let is_key = in_features
            && line.trim_start().strip_prefix("codex_git_commit").is_some_and(|rest| rest.trim_start().starts_with('='));
        if is_key {
            written = true;
        }
        out.push(if is_key { OFF } else { line });
    }
    if !written {
        if !in_features {
            out.extend(["", "[features]"]);
        }
        out.push(OFF);
    }
    let result = out.join("\n").trim_start_matches('\n').to_string() + "\n";
    eprintln!("codex_text bytes={}", result.len());
    result
}

/// Set the root key `include_commit_signature = false`.
/// Parameters: source - TOML text.
/// Returns: the updated text, with misplaced copies of the key removed.
fn vibe_text(source: &str) -> String {
    let text = squeeze_blank_lines(&remove_key(source, "include_commit_signature"));
    let table = Regex::new(r"(?m)^\[").expect("constant pattern").find(&text).map_or(text.len(), |found| found.start());
    let (root, tables) = text.split_at(table);
    let mut result = root.trim().to_string();
    if !result.is_empty() {
        result.push('\n');
    }
    result.push_str("include_commit_signature = false\n");
    if !tables.is_empty() {
        result.push('\n');
        result.push_str(tables);
    }
    eprintln!("vibe_text bytes={}", result.len());
    result
}

/// Find the table that a TOML line opens.
/// Parameters: line - one line, maybe with a trailing comment.
/// Returns: the header with its brackets, or None for other lines.
fn table_header(line: &str) -> Option<&str> {
    let header = line.split('#').next().unwrap_or_default().trim();
    (header.starts_with('[') && header.ends_with(']')).then_some(header)
}

/// Remove every line that sets a key, in any table.
/// Parameters: text - TOML text; key - bare key name.
/// Returns: the remaining text.
fn remove_key(text: &str, key: &str) -> String {
    Regex::new(&format!(r"(?m)^[ \t]*{key}[ \t]*=[^\n]*\n?")).expect("constant pattern").replace_all(text, "").into_owned()
}

/// Allow one blank line in a row and none at either end.
/// Parameters: text - any text.
/// Returns: the text, ending with a newline.
fn squeeze_blank_lines(text: &str) -> String {
    Regex::new(r"\n{3,}").expect("constant pattern").replace_all(text, "\n\n").trim().to_string() + "\n"
}

/// Remove a hook command from every event, with entries it leaves empty.
/// Parameters: hooks - Claude hooks by event; command - exact command.
/// Returns: None.
fn remove_command(hooks: &mut Object, command: &str) {
    for entries in hooks.values_mut().filter_map(Value::as_array_mut) {
        entries.retain_mut(|entry| match entry.get_mut("hooks").and_then(Value::as_array_mut) {
            Some(list) => {
                let before = list.len();
                list.retain(|hook| hook["command"] != command);
                !list.is_empty() || before == 0
            }
            None => true,
        });
    }
}

/// Add a hook command to an event unless it is already there.
/// Parameters: hooks - Claude hooks by event; event - event name; command - command to run.
/// Returns: None.
fn ensure_command(hooks: &mut Object, event: &str, command: &str) {
    let slot = hooks.entry(event).or_insert(Value::Null);
    if !slot.is_array() {
        *slot = json!([]);
    }
    let entries = slot.as_array_mut().expect("array set above");
    let present = |entry: &Value| entry["hooks"].as_array().is_some_and(|list| list.iter().any(|hook| hook["command"] == command));
    if entries.iter().any(present) {
        return;
    }
    let hook = json!({"type": "command", "command": command});
    let unmatched = entries.iter_mut().filter(|entry| entry.get("matcher").is_none_or(|matcher| matcher == ""));
    match unmatched.filter_map(|entry| entry.get_mut("hooks")?.as_array_mut()).next() {
        Some(list) => list.push(hook),
        None => entries.push(json!({"matcher": "", "hooks": [hook]})),
    }
}

/// Get a nested object, replacing any other type.
/// Parameters: parent - containing object; key - its key.
/// Returns: the nested object.
fn child_object<'a>(parent: &'a mut Object, key: &str) -> &'a mut Object {
    let slot = parent.entry(key).or_insert(Value::Null);
    if !slot.is_object() {
        *slot = json!({});
    }
    slot.as_object_mut().expect("object set above")
}

/// Read a JSON object and back up a file that holds anything else.
/// Parameters: path - settings file.
/// Returns: the object, empty when missing or invalid, or the file error.
fn read_object(path: &Path) -> io::Result<Object> {
    let bytes = match fs::read(path) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(Object::new()),
        Err(error) => return Err(error),
    };
    if let Ok(object) = serde_json::from_slice(&bytes) {
        return Ok(object);
    }
    let mut name: OsString = path.file_name().unwrap_or_default().into();
    name.push(".invalid.bak");
    let backup = path.with_file_name(name);
    fs::copy(path, &backup)?;
    eprintln!("Settings {} are not a JSON object; saved a copy as {}", path.display(), backup.display());
    Ok(Object::new())
}

/// Write a JSON object in the layout the CLIs use.
/// Parameters: path - settings file; root - complete settings.
/// Returns: nothing, or the file error.
fn write_object(path: &Path, root: Object) -> io::Result<()> {
    write_text(path, &(pyjson::dumps(&Value::Object(root), Some(2), true) + "\n"))
}

/// Read a text file that may be missing.
/// Parameters: path - file to read.
/// Returns: the text, None when missing, or the file error.
fn read_text(path: &Path) -> io::Result<Option<String>> {
    match fs::read_to_string(path) {
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        other => other.map(Some),
    }
}

/// Replace a config file, keeping its permissions and any symlink to it.
/// Parameters: path - config file; text - complete new content.
/// Returns: nothing, or the file error.
pub fn write_text(path: &Path, text: &str) -> io::Result<()> {
    if fs::read(path).is_ok_and(|current| current == text.as_bytes()) {
        eprintln!("write_text unchanged={}", path.display());
        return Ok(());
    }
    let target: PathBuf = fs::canonicalize(path).unwrap_or_else(|_| path.to_path_buf());
    let mode = fs::metadata(&target).map_or(0o644, |info| info.permissions().mode() & 0o777);
    atomic_file::write(&target, text, mode)
}
