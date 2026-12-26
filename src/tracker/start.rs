//! Register a launched agent without claiming that its prompt started.

use super::{console, now, queue, Tracker};
use crate::project;
use crate::state::home_dir;
use serde_json::{json, Value};
use std::io;

/// Fully parsed arguments for one registration.
#[derive(Debug, PartialEq)]
pub struct Start {
    pub token: String,
    pub label: String,
    pub kind: String,
    pub pid: i64,
    pub cwd: String,
    pub command: String,
    pub voice: String,
    pub codex_home: String,
    pub lmstudio_model: String,
    pub model_name: String,
    pub project_path: String,
    pub project_name: String,
    pub completion_message: String,
    pub feature_key: String,
    pub instance_number: String,
    pub codex_instance: String,
    pub agent_display: String,
    pub queue_id: String,
    pub followup_chain: String,
    pub kitty_window_id: String,
    pub terminal_device: String,
    pub quiet: bool,
}

/// Parse one complete start command.
/// Parameters: words - arguments after `start`.
/// Returns: typed registration fields, or None for the Python argument parser.
pub(crate) fn parse(words: &[&str]) -> Option<Start> {
    eprintln!("words=<redacted start arguments>");
    let quiet = words.contains(&"--quiet");
    let filtered: Vec<&str> = words.iter().copied().filter(|word| *word != "--quiet").collect();
    let names = [
        "--token", "--label", "--kind", "--pid", "--cwd", "--command", "--voice", "--codex-home",
        "--lmstudio-model", "--model-name", "--project-path", "--project-name", "--completion-message",
        "--feature-key", "--instance-number", "--codex-instance", "--agent-display", "--queue-id",
        "--followup-chain", "--kitty-window-id", "--terminal-device",
    ];
    let mut values = super::commands::options(&filtered, names)?.into_iter();
    let mut next = || values.next().flatten();
    let result = Start {
        token: next()?,
        label: next()?,
        kind: next()?,
        pid: next()?.parse().ok()?,
        cwd: next().unwrap_or_default(),
        command: next().unwrap_or_default(),
        voice: next().unwrap_or_default(),
        codex_home: next().unwrap_or_else(|| home_dir().join(".codex").display().to_string()),
        lmstudio_model: next().unwrap_or_default(),
        model_name: next().unwrap_or_default(),
        project_path: next().unwrap_or_default(),
        project_name: next().unwrap_or_default(),
        completion_message: next().unwrap_or_default(),
        feature_key: next().unwrap_or_default(),
        instance_number: next().unwrap_or_default(),
        codex_instance: next().unwrap_or_default(),
        agent_display: next().unwrap_or_default(),
        queue_id: next().unwrap_or_default(),
        followup_chain: next().unwrap_or_default(),
        kitty_window_id: next().unwrap_or_default(),
        terminal_device: next().unwrap_or_default(),
        quiet,
    };
    eprintln!("result=<parsed start> token=<redacted> kind={} pid={} quiet={quiet}", result.kind, result.pid);
    Some(result)
}

/// Tell whether a follow-up chain was requested with ACC's accepted words.
/// Parameters: value - raw follow-up setting.
/// Returns: whether the setting is enabled.
fn followup(value: &str) -> bool {
    eprintln!("value={value}");
    let result = matches!(value.to_lowercase().as_str(), "1" | "true" | "yes" | "y" | "on" | "shutdown" | "poweroff");
    eprintln!("result={result}");
    result
}

/// Register one launched agent under the tracker lock.
/// Parameters: tracker - files and log; start - typed registration fields.
/// Returns: zero after registration, or the first state error.
pub(crate) fn run(tracker: &Tracker, start: &Start) -> io::Result<u8> {
    eprintln!("tracker=<redacted> token=<redacted> kind={} pid={} quiet={}", start.kind, start.pid, start.quiet);
    let environment = |name: &str| std::env::var(name).unwrap_or_default();
    let fallback = |explicit: &str, name: &str| if explicit.is_empty() { environment(name) } else { explicit.to_string() };
    let model_name = fallback(&start.model_name, "ACC_MODEL_NAME");
    let feature_key = fallback(&start.feature_key, "ACC_FEATURE_KEY");
    let codex_instance = fallback(&start.codex_instance, "ACC_CODEX_INSTANCE");
    let note_id = environment("KBW_IN_PROGRESS_NOTE_ID");
    let notes_file = environment("KBW_NOTES_FILE");
    let displays = console::displays();
    let agent_display = if start.agent_display.is_empty() {
        displays.get(&start.kind).and_then(Value::as_str)
            .or_else(|| displays.get("codex").and_then(Value::as_str))
            .unwrap_or("Codex Agent").to_string()
    } else {
        start.agent_display.clone()
    };
    let task_description = project::answer(&project::Query::CommandTask { command: start.command.clone() });
    let followup_chain = followup(&start.followup_chain);
    tracker.update(|state| {
        queue::remove_ended_agents(tracker, state);
        let Some(agents) = state.get_mut("agents").and_then(Value::as_object_mut) else { return false };
        let row = json!({
            "token": start.token,
            "label": start.label,
            "kind": start.kind,
            "pid": start.pid,
            "cwd": start.cwd,
            "command": start.command,
            "voice": start.voice,
            "codex_home": start.codex_home,
            "lmstudio_model": start.lmstudio_model,
            "model_name": model_name,
            "project_path": start.project_path,
            "project_name": start.project_name,
            "completion_message": start.completion_message,
            "feature_key": feature_key,
            "phrase_automation_note_id": note_id,
            "phrase_automation_notes_file": notes_file,
            "codex_instance": codex_instance,
            "task_description": task_description,
            "instance_number": start.instance_number,
            "agent_display": agent_display,
            "queue_id": start.queue_id,
            "followup_chain": followup_chain,
            "kitty_window_id": start.kitty_window_id,
            "terminal_device": start.terminal_device,
            "started_at": now(),
            "active_turn": false,
            "active_started_at": "",
            "active_turn_id": "",
            "show_until": null,
        });
        agents.insert(start.token.clone(), row);
        true
    })?;
    tracker.log.add(&format!("registered {} {} pid={} awaiting-prompt-hook", start.kind, start.label, start.pid));
    if !start.quiet {
        println!("Tracking {}.", start.label);
    }
    eprintln!("result=0");
    Ok(0)
}
