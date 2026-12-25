//! The daily free tier of OpenCode: its usage and the retry after its limit.
//!
//! Without a paid plan OpenCode serves free models under a daily request
//! limit. Everything is read from OpenCode's own database, never the network.

pub mod resume;
pub mod usage;

use crate::state::home_dir;
use rusqlite::{Connection, OpenFlags, Result};
use std::path::{Path, PathBuf};
use std::time::Duration;

/// Seconds between two resets of the free tier.
pub const WINDOW_SECONDS: i64 = 24 * 3600;

/// Find an XDG directory.
///
/// Parameters: variable - environment name; fallback - path below the home directory.
/// Returns: the directory.
fn base(variable: &str, fallback: &str) -> PathBuf {
    let configured = std::env::var_os(variable).filter(|value| !value.is_empty());
    configured.map(PathBuf::from).unwrap_or_else(|| home_dir().join(fallback))
}

/// Find OpenCode's database.
///
/// Parameters: data_home - data directory of one session, or empty for the user's own.
/// Returns: the database file.
pub fn database_path(data_home: &str) -> PathBuf {
    let root = if data_home.is_empty() { base("XDG_DATA_HOME", ".local/share") } else { data_home.into() };
    root.join("opencode/opencode.db")
}

/// Find the published reading.
///
/// Parameters: state_home - replacement for the user's state directory.
/// Returns: the file the taskbar poller reads.
pub fn reading_path(state_home: Option<&Path>) -> PathBuf {
    let root = state_home.map(Path::to_path_buf).unwrap_or_else(|| base("XDG_STATE_HOME", ".local/state"));
    root.join("agentic-cli-status/opencode_free.json")
}

/// Open a database for reading. OpenCode may be writing to it.
///
/// Parameters: path - database file; wait - longest wait for a lock.
/// Returns: the connection, or the database error.
pub(crate) fn open(path: &Path, wait: Duration) -> Result<Connection> {
    let database = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(wait)?;
    Ok(database)
}
