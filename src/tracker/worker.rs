//! Compatibility handoff to the native Local queue worker.

use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::Command;

/// Replace this process with the worker installed beside the tracker.
/// Parameters: none; locates the current executable.
/// Returns: 1 when the worker is missing or cannot be executed; success never returns.
pub fn run() -> u8 {
    eprintln!("parameters=none");
    let worker = std::env::current_exe()
        .ok()
        .and_then(|path| path.parent().map(|folder| folder.join("acc-queue-worker")))
        .unwrap_or_else(|| PathBuf::from("acc-queue-worker"));
    if !worker.is_file() {
        eprintln!("{} is missing. Run the Agent Command Center installer.", worker.display());
        eprintln!("result=1");
        return 1;
    }
    let error = Command::new(&worker).exec();
    eprintln!("Cannot run {}: {error}", worker.display());
    eprintln!("result=1");
    1
}
