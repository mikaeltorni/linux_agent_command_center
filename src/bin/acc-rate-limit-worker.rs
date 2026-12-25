//! Background program that starts idle Codex and Antigravity quota windows.

use acc_tools::quota::{antigravity, Worker};
use acc_tools::state::store;
use acc_tools::{clock, tracker::Tracker};
use std::fs::DirBuilder;
use std::io;
use std::os::unix::fs::DirBuilderExt;
use std::os::unix::process::parent_id;
use std::process::ExitCode;
use std::time::Duration;

const PERIOD: Duration = Duration::from_secs(2);

/// Run beside the monitor and stop when it stops, or check once.
/// Parameters: none; the arguments are the tracker program, or `--once`, the program and a project.
/// Returns: 0 on success, 1 for a failed check or file error, 2 for wrong arguments.
fn main() -> ExitCode {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let words: Vec<&str> = arguments.iter().map(String::as_str).collect();
    let result = match words[..] {
        ["--once", program, project] => check_once(program, project),
        [program] if program != "--once" => run(program),
        _ => {
            eprintln!("usage: acc-rate-limit-worker [--once] TRACKER [PROJECT]");
            return ExitCode::from(2);
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-rate-limit-worker: {error}");
            ExitCode::FAILURE
        }
    }
}

/// Check the windows one time.
/// Parameters: program - tracker program; project - directory for the probes.
/// Returns: nothing, or the first failure after both checks ran.
fn check_once(program: &str, project: &str) -> io::Result<()> {
    let tracker = Tracker::from_env();
    let now = clock::now_micros() as f64 / 1e6;
    let codex = Worker::new(tracker.clone(), program.into(), project.into()).check_codex(now);
    codex.and(antigravity::check(&tracker, now))
}

/// Check the windows every two seconds. Only one worker runs at a time.
/// Parameters: program - tracker program.
/// Returns: nothing once the parent is gone, or a start error.
fn run(program: &str) -> io::Result<()> {
    let parent = parent_id();
    let tracker = Tracker::from_env();
    let _only = store::lock(&tracker.root.join("auto-rate-limit-worker.lock"))?;
    let directory = tracker.root.join("auto-rate-limit-work");
    DirBuilder::new().recursive(true).mode(0o700).create(&directory)?;
    let mut worker = Worker::new(tracker.clone(), program.into(), directory);
    let mut shown = [String::new(), String::new()];
    while parent_id() == parent {
        let now = clock::now_micros() as f64 / 1e6;
        let results = [("Codex", worker.check_codex(now)), ("Antigravity", antigravity::check(&tracker, now))];
        for ((name, result), shown) in results.into_iter().zip(&mut shown) {
            let error = result.err().map(|error| error.to_string()).unwrap_or_default();
            // A lasting error is logged once, not every two seconds.
            if error != *shown && !error.is_empty() {
                tracker.log.add(&format!("automatic {name} probe check failed error={error}"));
            }
            *shown = error;
        }
        std::thread::sleep(PERIOD);
    }
    Ok(())
}
