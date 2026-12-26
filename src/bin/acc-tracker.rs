//! Runs the ported `codex-agent-tracker` commands. The Python program runs every other command line.

use acc_tools::tracker::{commands::{self, python_program, Command}, Tracker};
use std::env;
use std::ffi::OsString;
use std::os::unix::process::CommandExt;
use std::process::{self, ExitCode};

/// Set by the Python program, so that an unknown command line cannot go back and forth.
const FROM_PYTHON: &str = "ACC_TRACKER_NATIVE_ONLY";

/// Run the command line.
///
/// Parameters: none; reads the command line and the environment.
/// Returns: the status of the command.
fn main() -> ExitCode {
    let words: Vec<OsString> = env::args_os().skip(1).collect();
    let text: Option<Vec<&str>> = words.iter().map(|word| word.to_str()).collect();
    if let Some(command) = text.and_then(|text| Command::parse(&text)) {
        return ExitCode::from(commands::run(&Tracker::from_env(), command));
    }
    if env::var_os(FROM_PYTHON).is_some() {
        eprintln!("acc-tracker: this command line is not supported");
        return ExitCode::from(2);
    }
    let program = python_program();
    let error = process::Command::new(&program).args(&words).exec();
    eprintln!("Cannot run {}: {error}", program.display());
    ExitCode::from(127)
}
