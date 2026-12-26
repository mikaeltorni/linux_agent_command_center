//! Records finished agents in the user's tracker environment file.

use super::{Row, distinct, identity, in_progress, read_json};
use crate::pytext::strip;
use serde_json::json;
use std::env;
use std::io;
use std::path::{Path, PathBuf};

const VARIABLE: &str = "ACC_CLI_WINDOW_DONE";
const ACTIVE_FILE: &str = "cli_window_active.json";

/// Locate the environment file.
///
/// Parameters: chosen - path from the caller.
/// Returns: the path, or nothing during tests that did not choose one.
pub fn env_path(chosen: Option<PathBuf>) -> Option<PathBuf> {
    chosen.or_else(|| match env::var("ACC_CLI_WINDOW_ENV_FILE") {
        Ok(path) if !strip(&path).is_empty() => Some(strip(&path).into()),
        _ if env::var("PYTEST_CURRENT_TEST").is_ok_and(|test| !test.is_empty()) => None,
        _ => Some(crate::state::home_dir().join(".config/codex-agent-tracker/env")),
    })
}

/// Read the value of a line that exports the finished agents.
///
/// Parameters: line - line of the environment file.
/// Returns: the raw value, or nothing for other lines.
fn exported(line: &str) -> Option<&str> {
    strip(line).strip_prefix("export ")?.strip_prefix(VARIABLE)?.strip_prefix('=')
}

/// Read the finished agents from the environment file text.
///
/// Parameters: text - file text.
/// Returns: distinct identities; the last export wins.
fn parse(text: &str) -> Vec<String> {
    let value = strip(text.lines().filter_map(exported).next_back().unwrap_or_default());
    let inner = ['\'', '"']
        .iter()
        .find_map(|quote| value.strip_prefix(*quote)?.strip_suffix(*quote))
        .unwrap_or(value)
        .replace(r"'\''", "'");
    distinct(inner.split(','))
}

/// Read the finished agents.
///
/// Parameters: path - environment file.
/// Returns: distinct identities, none when the file cannot be read.
pub fn read(path: Option<&Path>) -> Vec<String> {
    path.and_then(|path| std::fs::read_to_string(path).ok()).map(|text| parse(&text)).unwrap_or_default()
}

/// Replace the export line and keep all other lines.
///
/// Parameters: text - file text; done - identities.
/// Returns: the new text.
fn rewrite(text: &str, done: &[String]) -> String {
    let others: Vec<&str> = text.lines().filter(|line| exported(line).is_none()).collect();
    let mut kept = others.join("\n").trim_end_matches('\n').to_owned();
    if !kept.is_empty() {
        kept.push('\n');
    }
    kept + &format!("export {VARIABLE}='{}'\n", done.join(",").replace('\'', r"'\''"))
}

/// Add finished agents to the environment file.
///
/// Parameters: finished - identities; path - environment file.
/// Returns: every recorded identity, or why the file could not be changed.
fn record(finished: &[String], path: Option<&Path>) -> io::Result<Vec<String>> {
    let Some(path) = path else { return Ok(Vec::new()) };
    // An unreadable file must fail here: rewriting it would lose the user's settings.
    let text = match std::fs::read_to_string(path) {
        Err(error) if error.kind() != io::ErrorKind::NotFound => return Err(error),
        read => read.unwrap_or_default(),
    };
    let known = parse(&text);
    let merged = distinct(known.iter().chain(finished).map(String::as_str));
    if merged != known {
        crate::atomic_file::write(path, &rewrite(&text, &merged), 0o600)?;
    }
    Ok(merged)
}

/// Record agents that finished, or whose window vanished since the last call.
///
/// Parameters: windows - live windows; folder - state folder; path - environment file.
/// Returns: every recorded identity, or why a file could not be changed.
pub fn remember(windows: &[Row], folder: &Path, path: Option<&Path>) -> io::Result<Vec<String>> {
    let active_file = folder.join(ACTIVE_FILE);
    let stored = read_json(&active_file);
    let previous: Vec<&str> =
        stored["instance_ids"].as_array().into_iter().flatten().filter_map(|id| id.as_str()).collect();
    let (mut live, mut active, mut finished) = (Vec::new(), Vec::new(), Vec::new());
    for row in windows {
        let name = identity(row);
        if name.is_empty() || live.contains(&name) {
            continue;
        }
        if in_progress(row) { &mut active } else { &mut finished }.push(name.clone());
        live.push(name);
    }
    finished.extend(distinct(previous.iter().copied()).into_iter().filter(|name| !live.contains(name)));
    let recorded = record(&finished, path)?;
    if previous != active {
        crate::atomic_file::write(&active_file, &json!({ "instance_ids": active }).to_string(), 0o600)?;
    }
    Ok(recorded)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The last export counts, quotes are removed, and other lines survive.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn keeps_other_settings() {
        let text = "export A='1'\nexport ACC_CLI_WINDOW_DONE='x'\nexport ACC_CLI_WINDOW_DONE='it'\\''s, b,b'\n\n";
        assert_eq!(parse(text), ["it's", "b"]);
        let changed = rewrite(text, &["it's".into(), "c".into()]);
        assert_eq!(changed, "export A='1'\nexport ACC_CLI_WINDOW_DONE='it'\\''s,c'\n");
        assert_eq!(parse(&changed), ["it's", "c"]);
    }
}
