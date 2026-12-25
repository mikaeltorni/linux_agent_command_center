//! The files that say what to check and what is already known.

use crate::state::{expand_home, home_dir, state_dir};
use crate::tracker::{flag, read_or_empty, text, Object};
use crate::pytext;
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

/// File locations.
pub struct Settings {
    pub state: PathBuf,
    pub registry: PathBuf,
    notes_config: PathBuf,
    notes_file: Option<PathBuf>,
}

impl Settings {
    /// Locate the files of the current user.
    ///
    /// Parameters: none; reads the environment.
    /// Returns: the locations.
    pub fn from_env() -> Settings {
        let variable = |name: &str| std::env::var_os(name).filter(|value| !value.is_empty()).map(PathBuf::from);
        let config = variable("XDG_CONFIG_HOME").unwrap_or_else(|| home_dir().join(".config"));
        Settings {
            state: state_dir(),
            registry: variable("ACC_PROJECTS_FILE").unwrap_or_else(|| config.join("agent-command-center/projects.json")),
            notes_config: variable("KBW_NOTES_GIT_CONFIG").unwrap_or_else(|| config.join("phrase-automation/notes-git.conf")),
            notes_file: variable("KBW_NOTES_FILE"),
        }
    }
}

/// Take a list out of a document.
///
/// Parameters: document - decoded file; key - field name.
/// Returns: its items, or none when the field is not a list.
fn list(mut document: Object, key: &str) -> Vec<Value> {
    match document.remove(key) {
        Some(Value::Array(items)) => items,
        _ => Vec::new(),
    }
}

/// Read the recorded events.
///
/// Parameters: path - activity file.
/// Returns: its unchecked events.
pub fn read_entries(path: &Path) -> Vec<Value> {
    list(read_or_empty(path), "entries")
}

/// Read the users saved by the previous check.
///
/// Parameters: path - snapshot file.
/// Returns: complete snapshots by lower-case repository.
pub fn read_snapshots(path: &Path) -> Object {
    let complete = |value: &Value| value["slug"].as_str().is_some_and(|slug| !slug.is_empty()) && value["stars"].is_object() && value["forks"].is_object();
    read_or_empty(path)
        .into_iter()
        .filter(|(_, value)| complete(value))
        .map(|(key, value)| (key.to_lowercase(), json!({"slug": value["slug"], "stars": value["stars"], "forks": value["forks"]})))
        .collect()
}

/// List the visible registered checkouts.
///
/// Parameters: registry - project registry file.
/// Returns: existing Git checkouts in order, without repeats.
pub fn project_paths(registry: &Path) -> Vec<PathBuf> {
    let mut paths = Vec::new();
    for row in list(read_or_empty(registry), "projects").iter().filter_map(Value::as_object) {
        let configured = text(row, "path");
        if flag(row, "hidden") || configured.trim().is_empty() {
            continue;
        }
        let Ok(path) = fs::canonicalize(expand_home(configured, &home_dir())) else { continue };
        if path.join(".git").exists() && !paths.contains(&path) {
            paths.push(path);
        }
    }
    eprintln!("sources::project_paths count={}", paths.len());
    paths
}

/// Read the events of the older notes file, which knows earlier removals.
///
/// Parameters: settings - file locations.
/// Returns: its unchecked events.
pub fn notes_entries(settings: &Settings) -> Vec<Value> {
    let registered = read_or_empty(&settings.registry);
    let configured = Some(text(&registered, "notes_source")).filter(|path| !path.is_empty()).map(PathBuf::from);
    let source = settings.notes_file.clone().or(configured).or_else(|| notes_repository(&settings.notes_config));
    source.map(|path| list(read_or_empty(&path), "github_activity")).unwrap_or_default()
}

/// Locate the notes file of a configured notes repository.
///
/// Parameters: config - file of `key=value` lines.
/// Returns: the notes file, or None unless the repository is set up.
fn notes_repository(config: &Path) -> Option<PathBuf> {
    let config = fs::read_to_string(config).ok()?;
    let value = |wanted: &str| {
        let pairs = pytext::lines(&config).filter(|line| !pytext::strip(line).starts_with('#')).filter_map(|line| line.split_once('='));
        pairs.filter(|(key, _)| pytext::strip(key) == wanted).last().map(|(_, value)| pytext::strip(value)).filter(|value| !value.is_empty())
    };
    value("repo_slug")?;
    let folder = expand_home(value("repo_dir").filter(|_| value("mode") == Some("git"))?, &home_dir());
    folder.join(".git").is_dir().then(|| folder.join("notes.json"))
}
