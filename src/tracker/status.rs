//! Live status reporting and legacy pending-interrupt cleanup.

use super::{console, flag, lmstudio, queue, rows, scan, text, Object, Tracker};
use crate::clock;
use serde_json::{json, Value};
use std::io;
use std::time::Duration;

/// Select the sessions that the status console should show.
/// Parameters: state - agent table.
/// Returns: active or recently visible sessions in display order.
fn active_agents(state: &Object) -> Vec<Value> {
    eprintln!("state=<redacted>");
    let current = clock::now_micros();
    let mut result: Vec<Value> = rows(state, "agents")
        .map(|(_, agent)| agent)
        .filter(|agent| {
            flag(agent, "active_turn")
                || clock::parse_iso(text(agent, "show_until"))
                    .is_some_and(|until| current - until < 3_000_000)
        })
        .map(|agent| Value::Object(agent.clone()))
        .collect();
    result.sort_by_key(|agent| {
        let row = agent.as_object().expect("active rows are objects");
        let active = text(row, "active_started_at");
        if active.is_empty() { text(row, "started_at").to_string() } else { active.to_string() }
    });
    eprintln!("result={} active session(s)", result.len());
    result
}

/// Supply the configured provider names to the shared console renderer.
/// Parameters: none.
/// Returns: display names by agent kind.
fn displays() -> Value {
    eprintln!("parameters=none");
    let result = json!({
        "antigravity": "Google Antigravity",
        "vibe": "Mistral Vibe",
        "codex": "Codex Agent",
        "qwen": "Local",
        "api": "API",
        "claude": "Claude Agent",
        "cline": "Cline Agent",
        "grok": "Grok Agent",
        "openrouter": "OpenRouter",
        "nvidia": "NVIDIA",
        "opencode": "OpenCode"
    });
    eprintln!("result=<provider displays>");
    result
}

/// Refresh and print the live tracker status.
/// Parameters: tracker - files and log.
/// Returns: zero, or the first state or file error.
pub fn show(tracker: &Tracker) -> io::Result<u8> {
    eprintln!("tracker=<redacted>");
    let mut removed = Vec::new();
    let mut discovered = Vec::new();
    let mut stale_queue = Vec::new();
    let mut pending = false;
    let mut models_changed = false;
    let mut count = 0;
    let mut body = String::new();
    let mut shutdown = false;
    tracker.update(|state| {
        removed = queue::remove_ended_agents(tracker, state);
        discovered = scan::discover(tracker, state);
        pending = queue::deliver_interrupts(tracker, state);
        stale_queue = queue::cancel_orphans(tracker, state);
        let previous = state.get("lmstudio").cloned().unwrap_or_else(|| json!({}));
        let refreshed = lmstudio::refresh(previous.clone());
        models_changed = refreshed != previous;
        if models_changed {
            state.insert("lmstudio".into(), refreshed);
        }
        let agents = active_agents(state);
        count = agents.len();
        let usage = state.get("usage").cloned().unwrap_or_else(|| json!({}));
        let models = state.get("lmstudio").cloned().unwrap_or_else(|| json!({}));
        body = console::lines(&agents, &usage, &models, &displays());
        shutdown = flag(state, "shutdown_requested");
        !removed.is_empty() || !discovered.is_empty() || pending || !stale_queue.is_empty() || models_changed
    })?;
    if !removed.is_empty() {
        println!("Removed stale sessions: {}", removed.join(", "));
    }
    if !discovered.is_empty() {
        println!("Discovered live session(s): {}", discovered.join(", "));
    }
    if !stale_queue.is_empty() {
        println!("Removed stale queue item(s): {}", stale_queue.join(", "));
    }
    if count > 0 {
        println!("{count} tracked session(s) running:");
        print!("{body}");
    } else {
        println!("No tracked sessions running.");
    }
    if shutdown {
        println!("Shutdown is armed and will run when tracked sessions finish.");
    }
    eprintln!("result=0");
    Ok(0)
}

/// Clear legacy pending Local interrupts after an optional delay.
/// Parameters: tracker - files and log; delay - seconds to wait before taking the state lock.
/// Returns: zero, or an invalid-delay or state error.
pub fn process_pending(tracker: &Tracker, delay: f64) -> io::Result<u8> {
    eprintln!("tracker=<redacted> delay={delay}");
    if delay > 0.0 {
        let duration = Duration::try_from_secs_f64(delay)
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidInput, format!("invalid delay: {error}")))?;
        std::thread::sleep(duration);
    }
    tracker.update(|state| queue::deliver_interrupts(tracker, state))?;
    eprintln!("result=0");
    Ok(0)
}
