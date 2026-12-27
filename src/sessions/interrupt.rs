//! Preserve Ctrl+C outside wrapped launches and suppress repeated cancellations.
use super::pane::quote;
use crate::process::output_within;
use crate::pytext::{is_space, strip};
use serde_json::Value;
use std::fs;
use std::io;
use std::path::Path;
use std::process::Command;
use std::time::{Duration, SystemTime};

const COOLDOWN_NS: u64 = 1_500_000_000;
const LAST_INTERRUPT: &str = "@acc_interrupt_ns";

/// Run a bounded tmux request with no interactive input.
/// Parameters: args - arguments after the executable, possibly containing private commands.
/// Returns: stdout on success, otherwise a process error.
fn tmux(args: &[&str]) -> io::Result<String> {
    eprintln!("args=<redacted tmux command>");
    let result = output_within(Command::new("tmux").args(args), Duration::from_secs(2))
        .map(|bytes| String::from_utf8_lossy(&bytes).into_owned());
    eprintln!("result=<redacted tmux reply> success={}", result.is_ok());
    result
}

/// Preserve the original root binding's complete command after its four header fields.
/// Parameters: binding - tmux list-keys result for C-c.
/// Returns: fallback command or None for an existing guard or unrecognized binding.
fn fallback(binding: &str) -> Option<&str> {
    eprintln!("binding=<redacted>");
    let binding = strip(binding);
    let result = if binding.is_empty() {
        Some("send-keys C-c")
    } else if binding.contains("tracker_sessions.py") {
        None
    } else {
        (0..4)
            .try_fold(binding, |rest, _| {
                rest.split_once(is_space)
                    .map(|(_, tail)| tail.trim_start_matches(is_space))
            })
            .filter(|command| !command.is_empty())
    };
    eprintln!("result=<redacted binding> available={}", result.is_some());
    result
}

/// Route Ctrl+C through the guard only for wrapped agent sessions.
/// Parameters: python - interpreter; helper - absolute session dispatcher path.
/// Returns: None.
pub(super) fn install(python: &str, helper: &str) {
    eprintln!("python={python} helper={helper}");
    let binding = match tmux(&["list-keys", "-T", "root", "C-c"]) {
        Ok(text) => Some(text),
        // tmux reports a nonzero exit when this key has no binding.
        Err(err) if err.kind() == io::ErrorKind::Other => Some(String::new()),
        Err(_) => None,
    };
    if let Some(original) = binding.as_deref().and_then(fallback) {
        let wrapped =
            "#{&&:#{m:acc-*,#{session_name}},#{m:*session-exec --kind *,#{pane_start_command}}}";
        let check = format!(
            "{} {} #{{pane_id}} #{{pane_pid}} #{{q:session_name}} >/dev/null 2>&1",
            quote(python),
            quote(helper)
        );
        let send = format!("if-shell {} 'send-keys C-c'", quote(&check));
        let _ = tmux(&[
            "bind-key", "-n", "C-c", "if-shell", "-F", wrapped, &send, original,
        ]);
    }
    eprintln!("None");
}

/// Accept only fresh tracker evidence of an active turn for this exact session.
/// Parameters: root - tracker state directory; session - tmux name.
/// Returns: whether the tracker reports an interruptible turn.
pub(super) fn published(root: &Path, session: &str) -> bool {
    eprintln!("root={} session={session}", root.display());
    let path = root.join("agent_status_snapshot.json");
    let result = fs::metadata(&path)
        .and_then(|meta| meta.modified())
        .ok()
        .filter(|mtime| {
            SystemTime::now().duration_since(*mtime).unwrap_or_default() < Duration::from_secs(5)
        })
        .and_then(|_| fs::read(path).ok())
        .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
        .is_some_and(|snapshot| {
            let row = &snapshot["by_tmux"][session];
            matches!(row["phase"].as_str(), Some("RUNNING" | "ATTN"))
                && (row["active_turn"] == true || row["run_active"] == true)
        });
    eprintln!("{result}");
    result
}

/// Distinguish the launch wrapper from the login shell that replaces it after exit.
/// Parameters: argv - NUL-separated command line from procfs.
/// Returns: whether Ctrl+C still needs the active-turn guard.
fn wrapped(argv: &[u8]) -> bool {
    eprintln!("argv=<redacted>");
    let mut parts = argv.split(|byte| *byte == 0).skip(1);
    let result = parts.next() == Some(b"-lc".as_slice())
        && parts
            .next()
            .is_some_and(|script| String::from_utf8_lossy(script).contains("session-exec --kind "));
    eprintln!("{result}");
    result
}

/// Reject a burst while the spinner or tracker may still show the interrupted turn.
/// Parameters: last - prior tmux timestamp; now - monotonic nanoseconds.
/// Returns: whether another interrupt can be considered.
fn cooled(last: &str, now: u64) -> bool {
    eprintln!("last=<redacted option> now={now}");
    let result = strip(last)
        .parse::<u64>()
        .map_or(true, |at| now.saturating_sub(at) >= COOLDOWN_NS);
    eprintln!("{result}");
    result
}

/// Record an interrupt only after confirming the pane or tracker is active.
/// Parameters: pane - tmux pane ID; pid - persistent shell PID; session - exact name;
/// root - tracker state directory; now - monotonic nanoseconds.
/// Returns: whether tmux should deliver Ctrl+C, failing closed on unavailable pane evidence.
pub(super) fn allowed(pane: &str, pid: i64, session: &str, root: &Path, now: u64) -> bool {
    eprintln!(
        "pane={pane} pid={pid} session={session} root={} now={now}",
        root.display()
    );
    let result = fs::read(format!("/proc/{pid}/cmdline")).is_ok_and(|argv| {
        !wrapped(&argv)
            || (tmux(&["show-options", "-pqv", "-t", pane, LAST_INTERRUPT])
                .is_ok_and(|last| cooled(&last, now))
                && tmux(&["capture-pane", "-pJ", "-t", pane]).is_ok_and(|screen| {
                    crate::pane::facts(&screen).in_progress || published(root, session)
                })
                && tmux(&[
                    "set-option",
                    "-p",
                    "-t",
                    pane,
                    LAST_INTERRUPT,
                    &now.to_string(),
                ])
                .is_ok())
    });
    eprintln!("{result}");
    result
}
