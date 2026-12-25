//! Ordered delivery of turn events to the tracker.
//!
//! Each delivery takes a new lock file and waits for the previous one. The
//! tracker inherits its lock, which keeps the order even when we stop waiting.

use super::Launch;
use std::fs::{self, File, OpenOptions, TryLockError};
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const LAST_EVENT_TIMEOUT: Duration = Duration::from_secs(3);

/// Send events in order.
/// Parameters: launch - ACC run; path - lock file of the conversation; events - tracker arguments;
///   turn - turn ID; journal - locked journal, released once this delivery has its place in the queue.
/// Returns: nothing, or the first error.
pub fn send(launch: &Launch, path: &Path, events: &[Vec<String>], turn: &str, journal: File) -> io::Result<()> {
    eprintln!("dispatch::send events={}", events.len());
    let previous = OpenOptions::new().append(true).create(true).open(path)?;
    let staged = path.with_extension(format!("dispatch.{}", std::process::id()));
    let current = File::create(&staged)?;
    current.lock()?;
    fs::rename(&staged, path)?;
    drop(journal);
    if !await_turn(&previous)? {
        return Ok(());
    }
    keep_across_exec(&current)?;
    for (index, event) in events.iter().enumerate() {
        let mut command = Command::new(&launch.tracker);
        command.args(event).args(["--token", &launch.token, "--turn-id", turn]);
        command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        // SAFETY: setsid is async-signal-safe and touches no memory of this process.
        unsafe {
            command.pre_exec(|| {
                libc::setsid();
                Ok(())
            });
        }
        let mut child = command.spawn()?;
        if index + 1 < events.len() {
            child.wait()?;
            continue;
        }
        let started = Instant::now();
        while child.try_wait()?.is_none() && started.elapsed() < LAST_EVENT_TIMEOUT {
            std::thread::sleep(Duration::from_millis(5));
        }
    }
    Ok(())
}

/// Wait for the previous delivery, in the background when it is still running.
/// Parameters: previous - lock file of the previous delivery.
/// Returns: true in the process that must deliver, false in the one that returns to Antigravity.
fn await_turn(previous: &File) -> io::Result<bool> {
    match previous.try_lock() {
        Ok(()) => return Ok(true),
        Err(TryLockError::WouldBlock) => (),
        Err(TryLockError::Error(error)) => return Err(error),
    }
    if !detach()? {
        return Ok(false);
    }
    previous.lock()?;
    Ok(true)
}

/// Continue in a background process without the terminal or the caller's pipes.
/// Parameters: none.
/// Returns: true in the background process, false in the original one.
pub fn detach() -> io::Result<bool> {
    let sink = OpenOptions::new().read(true).write(true).open("/dev/null")?;
    // SAFETY: the program has one thread, so the child may keep running normal code.
    match unsafe { libc::fork() } {
        -1 => Err(io::Error::last_os_error()),
        0 => {
            // SAFETY: plain system calls on descriptors that this process owns.
            unsafe {
                libc::setsid();
                for target in 0..3 {
                    libc::dup2(sink.as_raw_fd(), target);
                }
            }
            Ok(true)
        }
        _ => Ok(false),
    }
}

/// Let child processes inherit a descriptor.
/// Parameters: file - open file.
/// Returns: nothing, or the system error.
fn keep_across_exec(file: &File) -> io::Result<()> {
    // SAFETY: the descriptor is open for the whole call.
    match unsafe { libc::fcntl(file.as_raw_fd(), libc::F_SETFD, 0) } {
        -1 => Err(io::Error::last_os_error()),
        _ => Ok(()),
    }
}
