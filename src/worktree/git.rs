//! Recognizes linked Git worktrees from their `.git` files, without running Git.

use crate::pytext::strip;
use crate::state::{expand_home, home_dir};
use std::collections::HashMap;
use std::fs;
use std::io;
use std::path::{Component, Path, PathBuf};

/// Answers kept while one request runs, so repeated paths are looked up once.
#[derive(Default)]
pub struct Lookups {
    paths: HashMap<String, String>,
    folders: HashMap<PathBuf, String>,
}

impl Lookups {
    /// Find the linked worktree that contains a path.
    ///
    /// Parameters: path - file or directory, which need not exist.
    /// Returns: the resolved worktree root, or "" for a main checkout, a submodule or no checkout.
    pub fn root(&mut self, path: &str) -> String {
        if let Some(known) = self.paths.get(path) {
            return known.clone();
        }
        let candidate = expand_home(path, &home_dir());
        // Collecting the components drops `.` and repeated slashes.
        let mut folder: PathBuf = candidate.components().collect();
        let result = if folder.is_absolute() {
            while !folder.is_dir() && folder.pop() {}
            self.folder_root(&folder)
        } else {
            String::new()
        };
        self.paths.insert(path.to_string(), result.clone());
        result
    }

    /// Tell whether a path is still the root of a linked worktree.
    ///
    /// Parameters: root - resolved worktree root.
    /// Returns: true when it is one.
    pub fn is_root(&mut self, root: &str) -> bool {
        self.root(root) == root
    }

    /// Find the linked worktree at or above an existing directory.
    ///
    /// Parameters: folder - absolute directory.
    /// Returns: the worktree root, or "".
    fn folder_root(&mut self, folder: &Path) -> String {
        let (mut walked, mut result) = (Vec::new(), String::new());
        for current in folder.ancestors() {
            if let Some(known) = self.folders.get(current) {
                result.clone_from(known);
                break;
            }
            walked.push(current.to_path_buf());
            if let Some(found) = marker_root(current) {
                result = found;
                break;
            }
        }
        self.folders.extend(walked.into_iter().map(|path| (path, result.clone())));
        result
    }
}

/// Read the `.git` entry of one directory.
///
/// Parameters: folder - directory to inspect.
/// Returns: the worktree root, "" for another kind of checkout, or None when there is no readable entry.
fn marker_root(folder: &Path) -> Option<String> {
    let marker = folder.join(".git");
    let kind = fs::metadata(&marker).ok()?;
    if kind.is_dir() {
        return Some(String::new());
    }
    if !kind.is_file() {
        return None;
    }
    let text = fs::read_to_string(&marker).ok()?;
    // Submodules also use a `.git` file, but theirs points below `modules`.
    let linked = strip(&text)
        .strip_prefix("gitdir:")
        .map(|target| folder.join(strip(target)))
        .is_some_and(|gitdir| {
            gitdir.parent().and_then(Path::file_name).is_some_and(|name| name == "worktrees") && gitdir.is_dir()
        });
    if linked { fs::canonicalize(folder).ok().map(|root| root.to_string_lossy().into_owned()) } else { Some(String::new()) }
}

/// Resolve a path like Python's `Path.resolve`: missing parts are kept.
///
/// Parameters: path - path to resolve; a relative one starts at the current directory.
/// Returns: the absolute path, or an error when the current directory is gone.
pub fn resolve(path: &Path) -> io::Result<PathBuf> {
    let whole = if path.is_absolute() { path.to_path_buf() } else { std::env::current_dir()?.join(path) };
    let mut result = PathBuf::from("/");
    for part in whole.components() {
        match part {
            Component::ParentDir => {
                result.pop();
            }
            Component::Normal(name) => {
                result.push(name);
                if let Ok(real) = fs::canonicalize(&result) {
                    result = real;
                }
            }
            _ => {}
        }
    }
    Ok(result)
}
