//! Find the checkout around a folder from its `.git` entry, without running Git.

use super::git::resolve;
use crate::pytext;
use std::fs;
use std::path::{Path, PathBuf};

/// The checkout that contains a folder.
pub struct Checkout {
    /// Top folder of this worktree.
    pub top: PathBuf,
    /// Git folder shared by every worktree of the repository.
    pub common: PathBuf,
}

/// Find the checkout around a folder.
///
/// Parameters: folder - absolute path.
/// Returns: the checkout, or None outside Git or for a missing folder.
pub fn find(folder: &Path) -> Option<Checkout> {
    if !folder.is_dir() {
        return None;
    }
    folder.ancestors().find_map(|top| {
        let marker = top.join(".git");
        let git = if marker.is_dir() {
            marker
        } else {
            let text = fs::read_to_string(&marker).ok()?;
            top.join(pytext::strip(text.strip_prefix("gitdir:")?))
        };
        if !git.join("HEAD").exists() {
            return None;
        }
        // Only linked worktrees name a shared folder of their own.
        let common = match fs::read_to_string(git.join("commondir")) {
            Ok(shared) => git.join(pytext::strip(&shared)),
            Err(_) => git,
        };
        Some(Checkout { top: top.to_path_buf(), common: resolve(&common).ok()? })
    })
}
