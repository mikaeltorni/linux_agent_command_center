//! State files shared with the Python tracker.
//!
//! Writers hold an exclusive `flock` on a separate lock file, write a sibling
//! temporary file and rename it. Readers need no lock, because a rename shows
//! them either the old or the new document.
pub mod registry;
pub mod store;

use std::path::{Path, PathBuf};

/// Locate the tracker state directory.
/// Parameters: none; reads the environment.
/// Returns: ACC_TRACKER_STATE_DIR, or the default below the home directory.
pub fn state_dir() -> PathBuf {
    std::env::var_os("ACC_TRACKER_STATE_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| home_dir().join(".local/state/codex-agent-tracker"))
}

/// Locate the home directory.
/// Parameters: none; reads the environment.
/// Returns: HOME, or an empty path when it is unset.
pub fn home_dir() -> PathBuf {
    std::env::var_os("HOME").map(PathBuf::from).unwrap_or_default()
}

/// Find a program that can be run.
/// Parameters: name - program name; reads PATH.
/// Returns: its path, or None when it is not installed.
pub fn find_program(name: &str) -> Option<PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    let runs = |path: &PathBuf| path.metadata().is_ok_and(|data| data.is_file() && data.permissions().mode() & 0o111 != 0);
    std::env::split_paths(&std::env::var_os("PATH")?).map(|folder| folder.join(name)).find(runs)
}

/// Replace a leading `~`.
/// Parameters: path - configured path; home - home directory.
/// Returns: the expanded path.
pub fn expand_home(path: &str, home: &Path) -> PathBuf {
    match path.strip_prefix('~') {
        Some("") => home.to_path_buf(),
        Some(rest) if rest.starts_with('/') => home.join(rest.trim_start_matches('/')),
        _ => PathBuf::from(path),
    }
}
