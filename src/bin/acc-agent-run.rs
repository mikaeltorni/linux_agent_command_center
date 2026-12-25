//! Wait for a tracked agent, then record its end.
//!
//! The Python launcher registers the run and replaces itself with this program,
//! so one small process, with the registered process ID, stays for the session.
//! It shares the agent's terminal and therefore prints nothing on success.
use std::ffi::OsString;
use std::os::unix::process::ExitStatusExt;
use std::process::{Command, ExitCode, Stdio};

const USAGE: &str = "usage: acc-agent-run TRACKER TOKEN MARKER COMMAND [ARGUMENT...]";
/// Exit status when the agent could not be started, as in a shell.
const NOT_STARTED: i32 = 127;

/// Run the agent and report how it ended.
/// Parameters: none; the arguments are the tracker program, the run token, a file to delete when
///     the agent ends (empty for none) and the agent command.
/// Returns: the agent's status, 128 plus the signal that ended it, 127 when it did not start or 2 for wrong usage.
fn main() -> ExitCode {
    let mut arguments = std::env::args_os().skip(1);
    let (Some(tracker), Some(token), Some(marker), Some(program)) =
        (arguments.next(), arguments.next(), arguments.next(), arguments.next())
    else {
        eprintln!("{USAGE}");
        return ExitCode::from(2);
    };
    let status = run(program, arguments);
    if !marker.is_empty() {
        let _ = std::fs::remove_file(marker);
    }
    let finished = Command::new(tracker)
        .arg("finish").arg("--token").arg(token).args(["--status", &status.to_string(), "--quiet"])
        .env_remove("ACC_RUN_ID").env_remove("ACC_GROK_WRAPPER_RUN_ID").env_remove("ATTS_LIFECYCLE_TRACKED")
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .status();
    if let Err(error) = finished {
        eprintln!("acc-agent-run: could not record the end of the session: {error}");
    }
    ExitCode::from(status as u8)
}

/// Run the agent in the foreground.
/// Parameters: program - agent executable; arguments - its arguments.
/// Returns: its shell-style status.
fn run(program: OsString, arguments: impl Iterator<Item = OsString>) -> i32 {
    let child = Command::new(&program).args(arguments).spawn();
    // The terminal sends Ctrl+C to the whole group. The agent decides what it means.
    // SAFETY: ignoring a signal installs no handler. The agent already has its own dispositions.
    unsafe {
        libc::signal(libc::SIGINT, libc::SIG_IGN);
        libc::signal(libc::SIGQUIT, libc::SIG_IGN);
    }
    match child.and_then(|mut child| child.wait()) {
        Ok(status) => status.code().unwrap_or_else(|| 128 + status.signal().unwrap_or(0)),
        Err(error) => {
            eprintln!("acc-agent-run: cannot start {}: {error}", program.to_string_lossy());
            NOT_STARTED
        }
    }
}
