//! Prints the token rates of every CLI and publishes the daily totals.
//!
//! The monitor keeps one running and reads a JSON line after every scan.

use acc_tools::clock;
use acc_tools::state::{home_dir, state_dir};
use acc_tools::token_usage::Scanner;
use std::io::{self, Read, Write};
use std::process::ExitCode;
use std::thread;
use std::time::Duration;

const PAUSE: Duration = Duration::from_secs(5);
const NICENESS: libc::c_int = 10;

/// Scan once, or until the reader is gone.
///
/// Parameters: none; arguments are `--once`, and optionally the time to report for in epoch seconds.
/// Returns: 0 on success, 1 when the rows cannot be written, 2 for wrong arguments.
fn main() -> ExitCode {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let now = arguments.get(1).map(|text| text.parse::<f64>().ok().filter(|now| now.is_finite()));
    let result = match (arguments.first().map(String::as_str), now) {
        (None, _) => follow(),
        (Some("--once"), None) if arguments.len() == 1 => print(&mut scanner(), None),
        (Some("--once"), Some(Some(now))) if arguments.len() == 2 => print(&mut scanner(), Some(now)),
        _ => {
            eprintln!("usage: acc-harness-rates [--once [EPOCH_SECONDS]]");
            return ExitCode::from(2);
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-harness-rates: {error}");
            ExitCode::FAILURE
        }
    }
}

/// Prepare the scan of the current user.
///
/// Parameters: none.
/// Returns: the scanner.
fn scanner() -> Scanner {
    Scanner::new(home_dir(), state_dir())
}

/// Print one line of rate rows.
///
/// Parameters: scanner - history reader; now - epoch seconds, or None for the current time.
/// Returns: nothing, or the write error.
fn print(scanner: &mut Scanner, now: Option<f64>) -> io::Result<()> {
    let rows = scanner.scan(now.unwrap_or_else(|| clock::now_micros() as f64 / 1e6));
    let mut output = io::stdout().lock();
    writeln!(output, "{rows}")?;
    output.flush()
}

/// Print the rows every few seconds. The program ends with the standard input.
///
/// Parameters: none.
/// Returns: the write error.
fn follow() -> io::Result<()> {
    thread::spawn(|| {
        let mut buffer = [0; 64];
        while io::stdin().read(&mut buffer).is_ok_and(|size| size > 0) {}
        std::process::exit(0);
    });
    // SAFETY: nice only changes the priority of this process.
    unsafe { libc::nice(NICENESS) };
    let mut scanner = scanner();
    loop {
        print(&mut scanner, None)?;
        thread::sleep(PAUSE);
    }
}
