//! Speak through the agent-tts program.

use super::{flag, Object};
use crate::clock;
use crate::state::home_dir;
use serde_json::Value;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

/// Announce that all agents finished.
/// Parameters: root - tracker state directory; message - what the last agent did, or empty; voice - its voice, or empty.
/// Returns: None.
pub fn all_finished(root: &Path, message: &str, voice: &str) {
    eprintln!("root=<state> message=<alert> voice={voice}");
    start(root, &completion_text(message), voice);
    eprintln!("None");
}

/// Punctuate a combined completion once for all announcement paths.
/// Parameters: message - final agent's completion text.
/// Returns: a complete sentence for the speech engine.
pub(super) fn completion_text(message: &str) -> String {
    eprintln!("message=<alert>");
    let message = crate::pytext::strip(message);
    let mut text = "All agents finished".to_string();
    if !message.is_empty() {
        text += &format!(" with {message}");
    }
    if !text.ends_with(['.', '!', '?']) {
        text.push('.');
    }
    eprintln!("result=<alert>");
    text
}

/// Announce that the last agent stopped at its rate limit.
/// Parameters: root - tracker state directory; row - status row of the agent; now - current time; voice - its voice, or empty.
/// Returns: None.
pub fn rate_limited(root: &Path, row: &Object, now: i64, voice: &str) {
    eprintln!("root=<state> row=<session> now={now} voice={voice}");
    start(root, &format!("All agents finished. {}", limit_text(row, now, true)), voice);
    eprintln!("None");
}

/// Identify the account that a rate limit belongs to.
/// Parameters: row - status row.
/// Returns: the agent kind and the account number.
pub fn limited_account(row: &Object) -> (&str, String) {
    eprintln!("row=<session>");
    let kind = super::text(row, "kind");
    let instance = match row.get("codex_instance") {
        Some(Value::String(name)) if kind == "codex" && !name.is_empty() => name.clone(),
        Some(Value::Number(number)) if kind == "codex" && flag(row, "codex_instance") => number.to_string(),
        _ => "1".into(),
    };
    eprintln!("result=<account>");
    (kind, instance)
}

/// Format a rate-limit alert for speech or the digital log.
/// Parameters: row - status row with deadline, now - epoch microseconds, spoken - use spoken clock wording.
/// Returns: formatted alert.
pub(super) fn limit_text(row: &Object, now: i64, spoken: bool) -> String {
    eprintln!("row=<session> now={now} spoken={spoken}");
    let (kind, instance) = limited_account(row);
    let name = match kind {
        "codex" => "Codex",
        "claude" => "Claude",
        "grok" => "Grok",
        "openrouter" => "OpenRouter",
        "nvidia" => "NVIDIA",
        "qwen" => "Local",
        "opencode" => "OpenCode",
        "antigravity" => "Antigravity",
        "cline" => "Cline",
        "api" => "API",
        other => other,
    };
    let mut result = format!("{name} instance {instance} rate limited.");
    let deadline = row.get("rate_speech_deadline").and_then(Value::as_f64).unwrap_or(0.0);
    let remaining = deadline - now as f64 / 1e6;
    if deadline != 0.0 && remaining > 0.0 {
        let minutes = ((remaining / 60.0).ceil() as i64).max(1);
        let parts: Vec<String> = [(minutes / 1440, "day"), (minutes / 60 % 24, "hour"), (minutes % 60, "minute")]
            .iter()
            .filter(|(count, _)| *count > 0)
            .map(|(count, unit)| format!("{count} {unit}{}", if *count == 1 { "" } else { "s" }))
            .collect();
        let (hour, minute) = clock::local_clock(deadline);
        let reset = if spoken { spoken_clock((hour, minute)) } else { format!("{hour:02}:{minute:02}") };
        result += &format!(" Reset in {} at {}.", parts.join(" and "), reset);
    }
    eprintln!("result=<alert>");
    result
}

/// Write a time of day as it is spoken.
/// Parameters: clock - hour and minute.
/// Returns: the words.
pub(super) fn spoken_clock(clock: (i32, i32)) -> String {
    eprintln!("clock={clock:?}");
    let result: String = match clock {
        (0, 0) => "midnight".into(),
        (12, 0) => "noon".into(),
        (hour @ 0..12, 0) => format!("{hour} o'clock"),
        (hour, 0) => format!("{hour} hundred"),
        (hour, minute @ 0..10) => format!("{hour} oh {minute}"),
        (hour, minute) => format!("{hour} {minute}"),
    };
    eprintln!("result={result}");
    result
}

/// Read a setting from the environment.
/// Parameters: name - variable name.
/// Returns: its value, or None when unset or empty.
pub fn variable(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|value| !value.is_empty())
}

/// Start the announcement without waiting for it. Nothing happens when agent-tts is not installed.
/// Parameters: root - tracker state directory; message - text to speak; voice - voice name, or empty for the default.
/// Returns: None.
fn start(root: &Path, message: &str, voice: &str) {
    eprintln!("speech::start message_chars={} voice={voice}", message.len());
    let local = home_dir().join(".local/bin/agent-tts");
    let engine = if local.is_file() { local } else { PathBuf::from("agent-tts") };
    let voice = Some(voice.to_string())
        .filter(|name| !name.is_empty())
        .or_else(|| variable("CODEX_TTS_VOICE"))
        .or_else(|| variable("CODEX__TTS_VOICE"))
        .unwrap_or_else(|| "af_aoede".into());
    let mut command = Command::new(engine);
    command.args(["announce", "--event", "finish", "--completion-message", message, "--voice", &voice]);
    command.env("ACC_TRACKER_STATE_DIR", root).env("ATTS_ANNOUNCE_WORKSPACE", "0").env_remove("ATTS_PLAYBACK_ALREADY_DEDUPED");
    if variable("ATTS_STATE_DIR").is_none() {
        command.env("ATTS_STATE_DIR", root);
    }
    command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY: setsid is async-signal-safe and touches no memory of this process.
    unsafe {
        command.pre_exec(|| {
            libc::setsid();
            Ok(())
        });
    }
    if let Ok(mut child) = command.spawn() {
        // Collect the exit status so that a long-running worker leaves no zombie.
        std::thread::spawn(move || child.wait());
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every branch of the spoken clock matches text taken from Python.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn clock_is_spoken() {
        let spoken = [((0, 0), "midnight"), ((12, 0), "noon"), ((9, 0), "9 o'clock"), ((15, 0), "15 hundred"), ((7, 5), "7 oh 5"), ((0, 30), "0 30")];
        for (clock, words) in spoken {
            assert_eq!(spoken_clock(clock), words);
        }
    }
}
