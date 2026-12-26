//! Places a terminal on the workspace, monitor and tile of its project, once its window is mapped.

use acc_tools::placement::desktop::{Job, place_now};
use std::process::ExitCode;

const USAGE: &str = "usage: acc-workspace-placement (--pid PID | --window ID) [--workspace 1-10] \
[--monitor 1-6] [--tile right|left|top|bottom]";

/// Read the command line.
///
/// Parameters: words - arguments after the program name.
/// Returns: the job, or a message for the user.
fn parse(words: &[String]) -> Result<Job, String> {
    let mut job = Job::default();
    let mut words = words.iter();
    while let Some(word) = words.next() {
        let (name, joined) = word.split_once('=').map_or((word.as_str(), None), |(name, value)| (name, Some(value)));
        let value = joined.or_else(|| words.next().map(String::as_str)).ok_or(format!("{name} needs a value"))?;
        let number = || value.parse::<i64>().map_err(|_| format!("{name} needs a number: {value}"));
        match name {
            "--pid" => job.pid = value.parse().map_err(|_| format!("invalid process ID: {value}"))?,
            "--window" => job.window = value.to_owned(),
            "--workspace" => job.workspace = Some(number()?),
            "--monitor" => job.monitor = Some(number()?),
            "--tile" if ["right", "left", "top", "bottom"].contains(&value) => job.tile = Some(value.to_owned()),
            "--tile" => return Err(format!("unknown tile: {value}")),
            _ => return Err(format!("unknown option: {name}")),
        }
    }
    if (job.pid == 0) == job.window.is_empty() {
        return Err("give either --pid or --window".into());
    }
    Ok(job)
}

/// Run the command.
///
/// Parameters: none.
/// Returns: 0 when a window was placed, 1 when none was, 2 for a wrong command line.
fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    if words.iter().any(|word| word == "-h" || word == "--help") {
        println!("{USAGE}");
        return ExitCode::SUCCESS;
    }
    match parse(&words) {
        Ok(job) => ExitCode::from(u8::from(!place_now(&job).placed)),
        Err(problem) => {
            eprintln!("{problem}\n{USAGE}");
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Read a command line written as one text.
    ///
    /// Parameters: line - arguments separated by spaces.
    /// Returns: the job or the message.
    fn job(line: &str) -> Result<Job, String> {
        parse(&line.split(' ').map(str::to_owned).collect::<Vec<_>>())
    }

    /// Exactly one target is required, and values are checked.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn needs_one_target() {
        let expected = Job { pid: 7, workspace: Some(3), tile: Some("left".into()), ..Job::default() };
        assert_eq!(job("--pid 7 --workspace=3 --tile left"), Ok(expected));
        for wrong in ["--workspace 3", "--pid 7 --window 8", "--pid x", "--pid 7 --tile middle", "--pid", "--what 1"] {
            assert!(job(wrong).is_err(), "{wrong}");
        }
    }
}
