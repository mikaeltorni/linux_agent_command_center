//! Runs short commands that must not hang their caller.

use std::io::{self, Read, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

/// Run a command and collect its output within a time limit.
///
/// Parameters: command - command to run; timeout - longest wait.
/// Returns: its output, or an error when it cannot run, fails or takes too long.
pub fn output_within(command: &mut Command, timeout: Duration) -> io::Result<Vec<u8>> {
    run_within(command.stdin(Stdio::null()), "", timeout)
}

/// Send a command its input and collect its output within a time limit.
///
/// Parameters: command - command to run; input - text for its standard input; timeout - longest wait.
/// Returns: its output, or an error when it cannot run, fails or takes too long.
pub fn reply_within(command: &mut Command, input: &str, timeout: Duration) -> io::Result<Vec<u8>> {
    run_within(command.stdin(Stdio::piped()), input, timeout)
}

/// Run a command whose standard input is already set.
///
/// Parameters: command - command to run; input - text for a piped standard input; timeout - longest wait.
/// Returns: its output, or an error when it cannot run, fails or takes too long.
fn run_within(command: &mut Command, input: &str, timeout: Duration) -> io::Result<Vec<u8>> {
    let mut child = command.stdout(Stdio::piped()).stderr(Stdio::null()).spawn()?;
    if let Some(mut pipe) = child.stdin.take() {
        let input = input.to_owned();
        // A command may answer without reading its input.
        thread::spawn(move || pipe.write_all(input.as_bytes()));
    }
    let (sender, receiver) = mpsc::channel();
    if let Some(mut pipe) = child.stdout.take() {
        thread::spawn(move || {
            let mut output = Vec::new();
            let outcome = pipe.read_to_end(&mut output).map(|_| output);
            // The receiver is gone after a timeout.
            let _ = sender.send(outcome);
        });
    }
    let Ok(output) = receiver.recv_timeout(timeout) else {
        child.kill()?;
        child.wait()?;
        return Err(io::ErrorKind::TimedOut.into());
    };
    let status = child.wait()?;
    if status.success() {
        output
    } else {
        Err(io::Error::other(status.to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A hung command is stopped and a failed one is an error.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn commands_are_bounded() {
        let run = |script: &str| output_within(Command::new("sh").args(["-c", script]), Duration::from_millis(500));
        assert_eq!(run("echo ok").unwrap(), b"ok\n");
        assert!(run("echo partial; exit 1").is_err());
        assert_eq!(run("exec sleep 30").unwrap_err().kind(), io::ErrorKind::TimedOut);
    }
}
