//! Turn and usage reports of Antigravity sessions.
//!
//! Antigravity runs the program for lifecycle hooks and for each refresh of its
//! status line. `scripts/antigravity_status.py` reads the files it writes.

pub mod dispatch;
pub mod history;
pub mod hooks_file;
pub mod publish;

use crate::nvidia_proxy::translate::truthy;
use crate::state::{self, registry};
use serde_json::{json, Value};
use std::io;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

/// One observed state of a conversation.
#[derive(Clone, Debug, PartialEq)]
pub struct Sample {
    pub conversation: String,
    pub at: f64,
    pub state: Value,
    pub total: Value,
    pub cwd: Value,
}

/// The ACC run that a payload belongs to.
#[derive(Clone, Debug)]
pub struct Launch {
    pub root: PathBuf,
    pub token: String,
    pub tracker: PathBuf,
    /// The payload came from a lifecycle hook, not from the status line.
    pub hook: bool,
    /// Lifecycle hooks report the turns, so the status line must not.
    pub hooks_enabled: bool,
}

/// Read the run from the environment.
/// Parameters: hook - whether a lifecycle hook started the program.
/// Returns: the run, or None outside ACC.
pub fn launch(hook: bool) -> Option<Launch> {
    let variable = |name: &str| std::env::var(name).ok().filter(|value| !value.is_empty());
    let hook_token = variable("ACC_ANTIGRAVITY_RUN_ID");
    let hooks_enabled = hook_token.is_some();
    let token = hook_token.or_else(|| variable("ACC_RUN_ID").filter(|_| !hook))?;
    let tracker = state::home_dir().join(".local/bin/codex-agent-tracker");
    Some(Launch { root: state::state_dir(), token, tracker, hook, hooks_enabled })
}

/// Record one payload and report its turn events to the tracker.
/// Parameters: launch - ACC run; bytes - payload; now - epoch seconds.
/// Returns: nothing, or the reason nothing was recorded.
pub fn handle(launch: &Launch, bytes: &[u8], now: f64) -> io::Result<()> {
    let payload: Value = serde_json::from_slice(bytes)?;
    let sample = if launch.hook { hook_sample(&payload, now) } else { status_sample(&payload, now) };
    eprintln!("antigravity_hook::handle hook={} state={:?}", launch.hook, sample.as_ref().map(|sample| &sample.state));
    let Some(sample) = sample else { return Ok(()) };
    if let Some(session) = std::env::var("ACC_ANTIGRAVITY_SESSION_ID").ok().filter(|session| !session.is_empty()) {
        bind(launch, &session, &sample.conversation)?;
    }
    publish::publish(launch, sample)
}

/// Read a status line payload.
/// Parameters: payload - decoded payload; now - epoch seconds.
/// Returns: the sample, or None without a valid conversation.
pub fn status_sample(payload: &Value, now: f64) -> Option<Sample> {
    let context = &payload["context_window"];
    let counts = ["total_input_tokens", "total_output_tokens"].map(|key| context[key].as_u64());
    Some(Sample {
        conversation: conversation_id(payload["conversation_id"].as_str()?)?,
        at: now,
        state: if truthy(&payload["tool_confirmation_pending"]) { "reviewing".into() } else { payload["agent_state"].clone() },
        total: match counts {
            [Some(input), Some(output)] => json!(input.saturating_add(output)),
            _ => Value::Null,
        },
        cwd: payload.get("cwd").cloned().unwrap_or_else(|| "".into()),
    })
}

/// Read a lifecycle hook payload.
/// Parameters: payload - decoded payload; now - epoch seconds.
/// Returns: the sample, or None for an event that does not change the turn.
pub fn hook_sample(payload: &Value, now: f64) -> Option<Sample> {
    let failed = truthy(&payload["error"]) || ["ERROR", "USER_CANCELED"].iter().any(|reason| payload["terminationReason"] == *reason);
    let state = match payload["hookEventName"].as_str()? {
        "PreInvocation" => "working",
        "Stop" if failed => "error",
        // Background work continues after this stop.
        "Stop" if payload["fullyIdle"] == false => return None,
        "Stop" => "idle",
        _ => return None,
    };
    status_sample(&json!({"conversation_id": payload["conversationId"], "cwd": payload["cwd"], "agent_state": state}), now)
}

/// Normalize a conversation ID, which becomes a file name.
/// Parameters: text - UUID with or without hyphens.
/// Returns: the lowercase hyphenated UUID, or None for anything else.
pub fn conversation_id(text: &str) -> Option<String> {
    let digits = text.trim_matches(['{', '}']).replace('-', "").to_ascii_lowercase();
    if digits.len() != 32 || !digits.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        return None;
    }
    Some([&digits[..8], &digits[8..12], &digits[12..16], &digits[16..20], &digits[20..]].join("-"))
}

/// Read the clock.
/// Parameters: none.
/// Returns: seconds since the epoch.
pub fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |elapsed| elapsed.as_secs_f64())
}

/// Save the first conversation of an ACC session, so ACC can reopen it.
/// Parameters: launch - ACC run; session - ACC session ID; conversation - native ID.
/// Returns: nothing, or the file error.
fn bind(launch: &Launch, session: &str, conversation: &str) -> io::Result<()> {
    if publish::launch_status(&launch.root, &launch.token)["conversation"] == conversation {
        return Ok(());
    }
    let row = registry::get(&launch.root, session)?.unwrap_or_default();
    if registry::text(&row, "kind") == "antigravity" && registry::text(&row, "runtime_session_id").is_empty() {
        registry::claim_runtime(&launch.root, session, conversation)?;
    }
    Ok(())
}

/// Name the file with the current state of a run.
/// Parameters: root - tracker state directory; token - run token.
/// Returns: the path; the name hides the token.
pub fn launch_status_path(root: &Path, token: &str) -> PathBuf {
    use sha2::{Digest, Sha256};
    let digest: String = Sha256::digest(token.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect();
    root.join("antigravity").join(format!("{digest}.launch"))
}
