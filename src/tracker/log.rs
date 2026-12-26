//! The tracker's event log.

use std::io::Write;
use std::path::PathBuf;

/// Append-only event log. A log that cannot be written is ignored.
#[derive(Clone, Debug)]
pub struct Log(PathBuf);

impl Log {
    /// Route test events into an isolated fixture.
    /// Parameters: path - temporary event file.
    /// Returns: log scoped to this file.
    #[cfg(test)]
    pub fn at(path: PathBuf) -> Log {
        eprintln!("path={path:?}");
        let result = Log(path);
        eprintln!("result={result:?}");
        result
    }

    /// Locate the log.
    /// Parameters: none; reads the environment.
    /// Returns: the log in ACC_LOG_DIR, or in the project folder.
    pub fn from_env() -> Log {
        let folder = std::env::var_os("ACC_LOG_DIR").map_or_else(
            || crate::state::home_dir().join("projects/linux_agent_command_center/.log"),
            PathBuf::from,
        );
        eprintln!("Log::from_env folder={}", folder.display());
        Log(folder.join("events.log"))
    }

    /// Add one event.
    /// Parameters: message - event text.
    /// Returns: None.
    pub fn add(&self, message: &str) {
        let Some(folder) = self.0.parent() else { return };
        let line = format!("{} {message}\n", super::now());
        let _ = std::fs::create_dir_all(folder)
            .and_then(|()| std::fs::OpenOptions::new().append(true).create(true).open(&self.0))
            .and_then(|mut file| file.write_all(line.as_bytes()));
    }
}
