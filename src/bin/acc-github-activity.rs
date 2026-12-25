//! Background program that records stars and forks of the registered projects.

use acc_tools::github_activity::{poll, Settings};
use acc_tools::state::store;
use acc_tools::{clock, tracker::Tracker};
use std::io;
use std::os::unix::process::parent_id;
use std::process::ExitCode;
use std::time::{Duration, Instant};

const PERIOD: Duration = Duration::from_secs(60);

/// Run beside the monitor and stop when it stops, or check once.
///
/// Parameters: none; the only argument is `--once`.
/// Returns: 0 on success, 1 for a file error, 2 for wrong arguments.
fn main() -> ExitCode {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let result = match arguments.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        [] => run(),
        ["--once"] => check().map(|_| ()),
        _ => {
            eprintln!("usage: acc-github-activity [--once]");
            return ExitCode::from(2);
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-github-activity: {error}");
            ExitCode::FAILURE
        }
    }
}

/// Check every project now.
///
/// Parameters: none.
/// Returns: the number of new events, or the first file error.
fn check() -> io::Result<usize> {
    poll(&Settings::from_env(), clock::now_micros() as f64 / 1e6)
}

/// Check every minute. Only one program runs at a time.
///
/// Parameters: none.
/// Returns: nothing once the parent is gone, or a lock error.
fn run() -> io::Result<()> {
    let parent = parent_id();
    let tracker = Tracker::from_env();
    let _only = store::lock(&tracker.root.join("github-activity.lock"))?;
    let mut shown = String::new();
    while parent_id() == parent {
        let error = check().err().map(|error| error.to_string()).unwrap_or_default();
        // A lasting error is logged once, not every minute.
        if error != shown && !error.is_empty() {
            tracker.log.add(&format!("GitHub activity check failed error={error}"));
        }
        shown = error;
        let checked = Instant::now();
        while checked.elapsed() < PERIOD && parent_id() == parent {
            std::thread::sleep(Duration::from_secs(1));
        }
    }
    Ok(())
}
