//! State files shared with the Python tracker.
//!
//! Writers hold an exclusive `flock` on a separate lock file, write a sibling
//! temporary file and rename it. Readers need no lock, because a rename shows
//! them either the old or the new document.
pub mod registry;
pub mod store;

use std::path::PathBuf;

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
