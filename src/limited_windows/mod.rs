//! Hides the terminals of agents that reached their limit, and brings them back when it ends.

mod ledger;
mod terminals;
pub mod timer;

use crate::clock;
use crate::quota::{status, variable};
use crate::tracker::scan::own_commands;
use ledger::Hidden;
use std::collections::HashSet;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;
use std::{fs, io};

const PID_FILE: &str = "rate-limit-watch.pid";
/// A limit ends on the minute, so the watcher does not need to look more often.
const INTERVAL: Duration = Duration::from_secs(30);

/// Minimize the terminals of blocked agents and start the watcher.
///
/// Parameters: root - tracker state directory.
/// Returns: how many terminals were hidden now and how many are hidden in total, or the file error.
pub fn hide(root: &Path) -> io::Result<(usize, usize)> {
    let _lock = ledger::lock(root)?;
    let (now, status) = (clock::now_micros() as f64 / 1e6, status());
    let before = ledger::read(root);
    let open = terminals::list(root);
    let blocked: Vec<_> = open.iter().filter_map(|terminal| Some((terminal, timer::blocked_until(&status, &terminal.kind, &terminal.codex_instance, now)?))).collect();
    if blocked.is_empty() {
        if !before.is_empty() {
            start_watcher(root)?;
        }
        return Ok((0, before.len()));
    }
    let names: HashSet<&str> = open.iter().map(|terminal| terminal.tmux_name.as_str()).collect();
    let mut hidden: Vec<Hidden> = before.into_iter().filter(|entry| names.contains(entry.tmux_name.as_str())).collect();
    let kept = hidden.len();
    for (terminal, deadline) in blocked {
        // A second press keeps the first entry.
        if hidden.iter().any(|entry| entry.tmux_name == terminal.tmux_name) || !terminals::minimize(&terminal.window_id) {
            continue;
        }
        let terminal = terminal.clone();
        hidden.push(Hidden {
            window_id: terminal.window_id,
            tmux_name: terminal.tmux_name,
            kind: terminal.kind,
            codex_instance: terminal.codex_instance,
            deadline: deadline as i64,
            hidden_at: now,
        });
    }
    ledger::write(root, &hidden)?;
    if !hidden.is_empty() {
        start_watcher(root)?;
    }
    Ok((hidden.len() - kept, hidden.len()))
}

/// Bring hidden terminals back and tile them.
///
/// Parameters: root - tracker state directory; when_ready - only those whose limit has ended.
/// Returns: how many left the list and how many stay hidden, or the file error.
pub fn show(root: &Path, when_ready: bool) -> io::Result<(usize, usize)> {
    let _lock = ledger::lock(root)?;
    let (now, status) = (clock::now_micros() as f64 / 1e6, status());
    // The current status decides: a limit can end early or be extended while the terminal is hidden.
    let waits = |entry: &Hidden| {
        when_ready && timer::blocked_until(&status, &entry.kind, &entry.codex_instance, now).is_some()
    };
    let (waiting, ready): (Vec<Hidden>, Vec<Hidden>) = ledger::read(root).into_iter().partition(waits);
    if !ready.is_empty() {
        // A closed window cannot come back, so it leaves the list too.
        let shown: Vec<String> = ready.iter().map(|entry| entry.window_id.clone()).filter(|window| terminals::restore(window)).collect();
        terminals::tile(&shown);
        ledger::write(root, &waiting)?;
    }
    Ok((ready.len(), waiting.len()))
}

/// Bring terminals back as their limits end.
///
/// Parameters: root - tracker state directory.
/// Returns: how many came back once none is hidden, or the file error.
pub fn watch(root: &Path) -> io::Result<usize> {
    let seconds = variable("ACC_RATE_LIMIT_WATCH_INTERVAL").and_then(|text| text.trim().parse::<f64>().ok());
    let interval = seconds.filter(|seconds| *seconds > 0.0).and_then(|seconds| Duration::try_from_secs_f64(seconds).ok()).unwrap_or(INTERVAL);
    let mut total = 0;
    loop {
        let (restored, waiting) = show(root, true)?;
        total += restored;
        if waiting == 0 {
            return Ok(total);
        }
        std::thread::sleep(interval);
    }
}

/// Start the watcher in the background unless it runs.
///
/// Parameters: root - tracker state directory.
/// Returns: nothing, or the error that kept it from starting.
fn start_watcher(root: &Path) -> io::Result<()> {
    let file = root.join(PID_FILE);
    let saved = fs::read_to_string(&file).ok().and_then(|text| text.trim().parse::<i32>().ok());
    // After a restart the number may belong to another program.
    let running = saved.and_then(|id| own_commands().remove(&id)).is_some_and(|words| words.last().is_some_and(|word| word == "watch"));
    if running {
        return Ok(());
    }
    let mut command = Command::new(std::env::current_exe()?);
    command.arg("--state-root").arg(root).arg("watch");
    command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY: setsid only detaches the new process from this terminal.
    unsafe {
        command.pre_exec(|| if libc::setsid() < 0 { Err(io::Error::last_os_error()) } else { Ok(()) });
    }
    fs::write(file, format!("{}\n", command.spawn()?.id()))
}
