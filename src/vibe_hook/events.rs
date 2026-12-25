//! Forward turns to the tracker and record the native conversation of a session.

use super::{is_child, text, variable, Payload};
use crate::state::{self, registry};
use crate::{nvidia_proxy::translate::truthy, pytext};
use serde_json::Value;
use std::fs;
use std::io::{self, Read};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// The prompt that ACC sends after a reboot. `tracker_sessions.py` holds the same text.
pub const BOOT_CONTINUATION_PROMPT: &str = "Continue the interrupted work in this conversation. \
    Use the existing workflow plan and check the current state before repeating any action.";
/// Linux refuses an argument of 128 KiB or more.
const PROMPT_LIMIT: usize = 120_000;
/// Turn start waits for the shared state lock and reserves the plan.
const START_TIMEOUT: Duration = Duration::from_secs(30);
const TIMEOUT: Duration = Duration::from_secs(10);

/// Handle one event of the main agent.
/// Parameters: payload - hook event.
/// Returns: nothing, or the reason the event was not recorded.
pub fn capture(payload: &Payload) -> io::Result<()> {
    let event = text(payload, "hook_event_name");
    eprintln!("events::capture event={event} child={}", is_child(payload));
    if is_child(payload) {
        return Ok(());
    }
    if event == "session_start" {
        return record_session(payload);
    }
    let Some(token) = run_token() else { return Ok(()) };
    let turn = text(payload, "turn_id");
    match event {
        "pre_agent" => {
            let prompt = argument(text(payload, "prompt"));
            tracker(&["turn-start", "--token", &token, "--turn-id", turn, "--prompt", &prompt], START_TIMEOUT, Stdio::null())?;
        }
        "post_agent" => {
            let mut arguments = vec!["turn-complete", "--token", &token, "--status", "0"];
            if !turn.is_empty() {
                arguments.extend(["--turn-id", turn]);
            }
            tracker(&arguments, TIMEOUT, Stdio::null())?;
        }
        "notification" if text(payload, "notification_type") == "turn_failed" => {
            if let Some(turn) = failed_turn(payload) {
                tracker(&["turn-complete", "--token", &token, "--turn-id", &turn, "--status", "1"], TIMEOUT, Stdio::null())?;
            }
        }
        _ => (),
    }
    Ok(())
}

/// Tell whether ACC's automatic prompt reached a conversation other than the saved one.
/// Parameters: payload - hook event.
/// Returns: true when Vibe must not run the prompt.
pub fn is_unmatched_recovery(payload: &Payload) -> bool {
    let session = variable("ACC_VIBE_SESSION_ID");
    if text(payload, "hook_event_name") != "pre_agent"
        || is_child(payload)
        || text(payload, "prompt") != BOOT_CONTINUATION_PROMPT
        || session.is_empty()
    {
        return false;
    }
    let row = registry::get(&state::state_dir(), &session).ok().flatten().unwrap_or_default();
    let expected = registry::text(&row, "runtime_session_id");
    let unmatched = registry::text(&row, "kind") != "vibe" || expected.is_empty() || text(payload, "session_id") != expected;
    eprintln!("events::is_unmatched_recovery {unmatched}");
    unmatched
}

/// Save the native conversation of a new session and reopen a turn that a reboot interrupted.
/// Parameters: payload - session start event.
/// Returns: nothing, or the file error.
fn record_session(payload: &Payload) -> io::Result<()> {
    let runtime = text(payload, "session_id");
    let session = variable("ACC_VIBE_SESSION_ID");
    if pytext::strip(runtime).is_empty() || session.is_empty() {
        return Ok(());
    }
    let root = state::state_dir();
    let Some(row) = registry::get(&root, &session)?.filter(|row| registry::text(row, "kind") == "vibe") else {
        return Ok(());
    };
    let transcript = Path::new(text(payload, "transcript_path"));
    let matches = transcript.is_absolute() && transcript.file_name().is_some_and(|name| name == runtime);
    registry::bind_runtime(&root, &session, runtime, matches.then_some(transcript))?;
    let resumed = matches && text(payload, "source") == "resume" && registry::text(&row, "runtime_session_id") == runtime;
    let Some(token) = run_token().filter(|_| resumed) else { return Ok(()) };
    let transcript = transcript.to_string_lossy();
    let output = tracker(&["vibe-resumed-turn", "--session", &session, "--transcript", &transcript], START_TIMEOUT, Stdio::piped())?;
    let turn = output.trim();
    if !turn.is_empty() {
        tracker(&["turn-start", "--token", &token, "--turn-id", turn], TIMEOUT, Stdio::null())?;
    }
    Ok(())
}

/// Read the ACC run of this Vibe process. A Vibe started inside another agent
/// inherits that agent's run, which its turns must not touch.
/// Parameters: none; reads the environment.
/// Returns: the run token, or None for another harness or no run.
fn run_token() -> Option<String> {
    Some(variable("ACC_RUN_ID")).filter(|token| token.starts_with("vibe-"))
}

/// Make a prompt fit a command-line argument.
/// Parameters: prompt - submitted text.
/// Returns: the prompt without null characters, cut at the size limit.
fn argument(prompt: &str) -> String {
    let mut prompt = prompt.replace('\0', "");
    prompt.truncate(prompt.floor_char_boundary(PROMPT_LIMIT));
    prompt
}

/// Run a tracker command.
/// Parameters: arguments - command and its options; timeout - longest wait;
///   output - a pipe to read the output, only for commands that leave no background process behind.
/// Returns: the output, or an error when it cannot start or takes too long.
fn tracker(arguments: &[&str], timeout: Duration, output: Stdio) -> io::Result<String> {
    eprintln!("events::tracker command={}", arguments[0]);
    let started = Instant::now();
    let mut child = Command::new(state::home_dir().join(".local/bin/codex-agent-tracker"))
        .args(arguments)
        .stdin(Stdio::null())
        .stdout(output)
        .stderr(Stdio::null())
        .spawn()?;
    // Commands print at most a few lines, which the pipe holds until the exit.
    while child.try_wait()?.is_none() {
        if started.elapsed() > timeout {
            child.kill()?;
            child.wait()?;
            return Err(io::Error::new(io::ErrorKind::TimedOut, format!("{} took too long", arguments[0])));
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    let mut output = String::new();
    if let Some(mut pipe) = child.stdout.take() {
        pipe.read_to_string(&mut output)?;
    }
    eprintln!("events::tracker bytes={}", output.len());
    Ok(output)
}

/// Find the failed turn in Vibe's journal, as the notification does not name it.
/// Parameters: payload - failure notification.
/// Returns: the turn ID, or None when the latest state is not a failure of this session.
fn failed_turn(payload: &Payload) -> Option<String> {
    let (session, transcript) = (text(payload, "session_id"), text(payload, "transcript_path"));
    if session.is_empty() || transcript.is_empty() {
        return None;
    }
    let mut files: Vec<_> = fs::read_dir(Path::new(transcript).join("journal"))
        .ok()?
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| path.to_string_lossy().ends_with(".jsonl"))
        .collect();
    files.sort();
    for path in files.iter().rev() {
        for line in fs::read_to_string(path).ok()?.lines().rev() {
            let record: Value = serde_json::from_str(line).ok()?;
            if record["type"] != "projection_delta" {
                continue;
            }
            let deltas = record["payload"]["delta"].as_array().into_iter().flatten().rev();
            if let Some(latest) = deltas.map(|delta| &delta["state"]["latestTurn"]).find(|latest| latest.is_object()) {
                let failed = latest["sessionId"] == session && latest["status"] == "failed" && truthy(&latest["id"]);
                return latest["id"].as_str().filter(|_| failed).map(|turn| pytext::strip(turn).to_string());
            }
        }
    }
    None
}
