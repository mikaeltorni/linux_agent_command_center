//! Prints how accurate the recorded task-time forecasts were. The history is only read.
use acc_tools::pyjson;
use acc_tools::state::{expand_home, home_dir};
use acc_tools::task_time::accuracy;
use std::path::{Component, PathBuf};
use std::process::ExitCode;

const HISTORY: &str = "task_time_history.sqlite3";
const USAGE: &str = "usage: acc-estimate-accuracy [-h] [--state-dir STATE_DIR] [--json]";
const HELP: &str = "
Compare recorded task-time forecasts with the measured work.

options:
  -h, --help            show this help message and exit
  --state-dir STATE_DIR
                        ACC state directory containing task_time_history.sqlite3
  --json                print the evaluation as JSON";

/// What the command line asks for.
struct Options {
    state_dir: Option<String>,
    json: bool,
    help: bool,
}

/// Read the command line.
/// Parameters: words - arguments after the program name.
/// Returns: the options, or a message for the user.
fn parse(words: impl IntoIterator<Item = String>) -> Result<Options, String> {
    let mut options = Options { state_dir: None, json: false, help: false };
    let mut words = words.into_iter();
    while let Some(word) = words.next() {
        match word.as_str() {
            "-h" | "--help" => options.help = true,
            "--json" => options.json = true,
            "--state-dir" => {
                let value = words.next().filter(|value| !value.starts_with('-'));
                options.state_dir = Some(value.ok_or("argument --state-dir: expected one argument")?);
            }
            _ => match word.strip_prefix("--state-dir=") {
                Some(value) => options.state_dir = Some(value.into()),
                None => return Err(format!("unrecognized arguments: {word}")),
            },
        }
    }
    Ok(options)
}

/// Choose the state folder.
/// Parameters: chosen - folder from the command line.
/// Returns: that folder, the configured one or the default, without redundant separators.
fn state_dir(chosen: Option<String>) -> PathBuf {
    let home = home_dir();
    let configured = || std::env::var_os("ACC_TRACKER_STATE_DIR").filter(|value| !value.is_empty());
    let path = match chosen.filter(|value| !value.is_empty()) {
        Some(value) => expand_home(&value, &home),
        None => configured().map(PathBuf::from).unwrap_or_else(|| home.join(".local/state/codex-agent-tracker")),
    };
    let clean: PathBuf = path.components().filter(|part| *part != Component::CurDir).collect();
    if clean.as_os_str().is_empty() { ".".into() } else { clean }
}

/// Run the command.
/// Parameters: none; reads the command line.
/// Returns: 0 on success, 1 when the report cannot be written, 2 for wrong arguments.
fn main() -> ExitCode {
    let options = match parse(std::env::args().skip(1)) {
        Ok(options) => options,
        Err(message) => {
            eprintln!("{USAGE}\nacc-estimate-accuracy: error: {message}");
            return ExitCode::from(2);
        }
    };
    if options.help {
        println!("{USAGE}\n{HELP}");
        return ExitCode::SUCCESS;
    }
    let folder = state_dir(options.state_dir);
    let report = accuracy::evaluate(&folder, &folder.join(HISTORY));
    if !options.json {
        println!("{}", report.text());
        return ExitCode::SUCCESS;
    }
    match serde_json::to_value(&report) {
        Ok(value) => {
            println!("{}", pyjson::dumps(&value, Some(2), true));
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("acc-estimate-accuracy: {error}");
            ExitCode::FAILURE
        }
    }
}
