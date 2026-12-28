//! Finds the placement of a project in the notes documents and the shared registry.

use super::{Placement, integer, monitor, registry, tile, workspace};
use crate::process::output_within;
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{Map, Value, json};
use std::env;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Command;
use std::time::Duration;

const NOTES_VARIABLE: &str = "KBW_NOTES_FILE";
const WORKTREE_STORE: &str = ".worktrees";
const GIT_WAIT: Duration = Duration::from_secs(10);

/// What to resolve, and where its notes may be.
#[derive(Deserialize)]
pub struct Query {
    project_path: String,
    /// `KBW_NOTES_FILE` of the session launch.
    #[serde(default)]
    launch_notes: String,
    /// `KBW_NOTES_FILE` of other registered sessions.
    #[serde(default)]
    other_notes: Vec<String>,
    /// Documents to use in place of the discovered ones.
    #[serde(default)]
    notes_files: Option<Vec<PathBuf>>,
}

/// Expand a leading `~`.
///
/// Parameters: path - path text.
/// Returns: the expanded path.
pub fn expand_home(path: &str) -> PathBuf {
    let home = || PathBuf::from(env::var_os("HOME").unwrap_or_default());
    match path.strip_prefix('~') {
        Some("") => home(),
        Some(rest) if rest.starts_with('/') => home().join(rest.trim_start_matches('/')),
        _ => PathBuf::from(path),
    }
}

/// Resolve symlinks and `..`, also below a missing directory.
///
/// Parameters: path - any path.
/// Returns: the absolute physical path.
pub fn physical(path: &Path) -> PathBuf {
    let absolute = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
    let mut resolved = PathBuf::new();
    for part in absolute.components() {
        match part {
            Component::ParentDir => {
                resolved.pop();
            }
            part => resolved.push(part),
        }
        if let Ok(real) = fs::canonicalize(&resolved) {
            resolved = real;
        }
    }
    resolved
}

/// Map a linked worktree to its repository by the worktree store's naming.
///
/// Parameters: path - worktree or repository path.
/// Returns: the repository path, or the path itself outside a store.
pub(crate) fn canonical(path: &str) -> String {
    eprintln!("path=<private>");
    let cleaned = strip(path).trim_end_matches('/');
    let parts: Vec<Component> = Path::new(cleaned).components().collect();
    let store = parts.iter().position(|part| part.as_os_str() == WORKTREE_STORE);
    let repository = store.and_then(|store| {
        let name = parts.get(store + 1)?.as_os_str().to_str()?.split("-wt-").next()?;
        let folder: PathBuf = parts[..store].iter().collect();
        (!name.is_empty()).then(|| folder.join(name).to_string_lossy().into_owned())
    });
    let result = repository.unwrap_or_else(|| cleaned.to_owned());
    eprintln!("result=<private checkout>");
    result
}

/// Ask Git for the main checkout of a directory.
///
/// Parameters: path - directory.
/// Returns: the main checkout, or nothing outside a repository.
pub fn repository_root(path: &Path) -> Option<PathBuf> {
    let git = |folder: &Path, words: &[&str]| -> Option<String> {
        let output = output_within(Command::new("git").arg("-C").arg(folder).args(words), GIT_WAIT).ok()?;
        String::from_utf8(output).ok()
    };
    let found = git(path, &["rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"])?;
    let (root, common) = strip(&found).split_once('\n')?;
    let common = physical(Path::new(common));
    if common.file_name().is_some_and(|name| name == ".git") {
        return common.parent().map(Path::to_path_buf);
    }
    let listed = git(Path::new(root), &["worktree", "list", "--porcelain"])?;
    Some(physical(Path::new(listed.lines().next()?.strip_prefix("worktree ")?)))
}

/// List the notes documents that may describe a project, best first.
///
/// Parameters: query - project and known documents.
/// Returns: distinct paths, which may not exist.
pub fn notes_files(query: &Query) -> Vec<PathBuf> {
    let checkout = expand_home(&canonical(&query.project_path));
    let projects = match checkout.parent() {
        Some(parent) if parent.file_name().is_some_and(|name| name == "projects") => parent.to_path_buf(),
        _ => expand_home("~/projects"),
    };
    let store = |project: &str| projects.join(project).join(".notes-session/notes.json");
    let explicit = |text: &str| Some(strip(text)).filter(|text| !text.is_empty()).map(expand_home);
    let mut found = Vec::new();
    found.extend(explicit(&query.launch_notes));
    found.extend(explicit(&env::var(NOTES_VARIABLE).unwrap_or_default()));
    found.extend([store("linux_keyboard_workflows"), store("phrase_automation")]);
    found.extend(query.other_notes.iter().filter_map(|text| explicit(text)));
    let mut distinct = Vec::new();
    for path in found {
        if !distinct.contains(&path) {
            distinct.push(path);
        }
    }
    distinct
}

/// Read a document's monitor and tile for a workspace.
///
/// Parameters: document - notes document; number - workspace.
/// Returns: the settings, or nothing without an entry.
fn workspace_settings(document: &Value, number: i64) -> Option<(Option<i64>, Option<String>)> {
    let settings = document.get("workspace_placements")?.get(number.to_string())?.as_object()?;
    let screen = integer(settings.get("monitor")).and_then(monitor);
    let half = settings.get("tile").and_then(Value::as_str).and_then(tile);
    (!settings.is_empty()).then_some((screen, half))
}

/// Find a project's placement in one document.
///
/// Parameters: document - notes document; projects - effective project records; path - checkout.
/// Returns: the placement, or nothing when no project owns the path.
fn from_document(document: &Value, projects: &[Value], path: &str) -> Option<Placement> {
    let mut owners = Map::new();
    for project in projects {
        let folder = strip(project["path"].as_str().unwrap_or_default()).trim_end_matches('/');
        if let Some(number) = integer(project.get("workspace")).and_then(workspace).filter(|_| !folder.is_empty()) {
            owners.insert(folder.to_owned(), number.into());
        }
    }
    let cleaned = strip(path).trim_end_matches('/').to_owned();
    let number = [canonical(&cleaned), cleaned].iter().rev().filter(|path| !path.is_empty()).find_map(|path| {
        Path::new(path).ancestors().find_map(|folder| owners.get(folder.to_str()?)?.as_i64())
    })?;
    let (monitor, tile) = workspace_settings(document, number).unwrap_or_default();
    Some(Placement { workspace: Some(number), monitor, tile })
}

/// Resolve a project's placement, falling back to the default workspace.
///
/// Parameters: query - project and known documents; events - receives messages for the caller's log.
/// Returns: the placement, or why the shared settings are unusable.
pub fn placement(query: &Query, events: &mut Vec<Value>) -> Result<Placement, String> {
    let given = Path::new(&query.project_path);
    let root = given.is_dir().then(|| repository_root(given)).flatten();
    let path = root.map_or_else(|| query.project_path.clone(), |root| root.to_string_lossy().into_owned());
    let candidates = query.notes_files.clone().unwrap_or_else(|| {
        notes_files(&Query {
            project_path: path.clone(),
            launch_notes: query.launch_notes.clone(),
            other_notes: query.other_notes.clone(),
            notes_files: None,
        })
    });
    let mut documents: Vec<Value> = Vec::new();
    for candidate in candidates {
        let text = fs::read_to_string(&candidate).map_err(|error| error.to_string());
        match text.and_then(|text| serde_json::from_str(&text).map_err(|error| error.to_string())) {
            Ok(document) => documents.push(document),
            Err(error) => events.push(json!(["debug", format!(
                "workspace placement document skipped path={}: {error}", candidate.display()
            )])),
        }
    }
    if documents.is_empty() {
        documents.push(json!({}));
    }
    for document in documents.iter().filter(|document| document.is_object()) {
        let legacy = document.get("projects").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default();
        if let Some(found) = from_document(document, &registry::project_rows(legacy, None)?, &path) {
            return Ok(found);
        }
    }
    let Some(number) = registry::default_workspace().unwrap_or_default() else { return Ok(Placement::default()) };
    let (monitor, tile) =
        documents.iter().find_map(|document| workspace_settings(document, number)).unwrap_or_default();
    Ok(Placement { workspace: Some(number), monitor, tile })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A worktree belongs to its repository, and another path to itself.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn worktrees_map_to_their_repository() {
        assert_eq!(canonical("/p/.worktrees/demo-wt-task/src"), "/p/demo");
        assert_eq!(canonical(" /p/demo/ "), "/p/demo");
        assert_eq!(canonical(""), "");
    }

    /// A project owns its subfolders, and unusable settings are dropped.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn documents_place_nested_paths() {
        let projects = [json!({"path": "/p/demo/", "workspace": 3}), json!({"path": "/p/flag", "workspace": true})];
        let document = json!({"workspace_placements": {"3": {"monitor": 9, "tile": " LEFT "}}});
        let expected = Placement { workspace: Some(3), monitor: None, tile: Some("left".into()) };
        assert_eq!(from_document(&document, &projects, "/p/demo/src"), Some(expected));
        assert_eq!(from_document(&document, &projects, "/p/flag"), None);
    }
}
