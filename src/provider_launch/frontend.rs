//! Route parsed launcher options before requesting external effects.
use crate::pytext::is_space;
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
pub(crate) struct Entry {
    kind: String,
    command: String,
    tokens: Vec<String>,
    commit: bool,
    resume: bool,
    tty: bool,
    catalog: bool,
}

/// Resolve shortcuts before reading stdin or consulting launch settings.
/// Parameters: entry - parsed provider, prompt tokens, modes and terminal capabilities.
/// Returns: dispatch target and any account arguments or model-list command.
pub(super) fn route(entry: Entry) -> Value {
    eprintln!("entry=<private launch>");
    let kind = entry.kind.as_str();
    let result = if kind == "codex"
        && matches!(entry.command.as_str(), "ca" | "cx")
        && !entry.commit
        && entry.tokens.first().is_some_and(|s| s == "instance")
    {
        json!(["instance", &entry.tokens[1..]])
    } else if kind == "grok" && entry.resume && entry.tty && entry.tokens.is_empty() {
        json!(["picker", null])
    } else if !entry.resume
        && entry.tokens == ["ls"]
        && (kind == "claude"
            || (entry.catalog && matches!(kind, "codex" | "openrouter" | "nvidia" | "grok")))
    {
        json!([
            "models",
            if kind == "claude" {
                "cca"
            } else {
                &entry.command
            }
        ])
    } else {
        json!(["launch", null])
    };
    eprintln!("result=<private route>");
    result
}

#[derive(Deserialize)]
pub(crate) struct Launch {
    kind: String,
    command: String,
    present: bool,
    research: bool,
    commit: bool,
    resume: bool,
    probe: bool,
    pinned: bool,
    goal: bool,
    no_goal: bool,
    recursive: bool,
}

/// Reject missing instructions except for interactive, commit and continuation launches.
/// Parameters: launch - resolved input availability and provider options.
/// Returns: user-facing error or none when the prompt is accepted.
fn missing_prompt(launch: &Launch) -> Option<String> {
    eprintln!("launch=<private>");
    let result = if launch.present
        || launch.commit
        || launch.resume
        || launch.research
        || matches!(launch.kind.as_str(), "vibe" | "antigravity")
    {
        None
    } else {
        let name = match launch.kind.as_str() {
            "cline" => "cla",
            "opencode" => "oca",
            "grok" => "ga",
            _ => &launch.command,
        };
        Some(format!("{name} requires a prompt."))
    };
    eprintln!("{result:?}");
    result
}

/// Choose title, prompt decoration, commit skill and account behavior together.
/// Parameters: launch - provider, parsed flags, input availability and account facts.
/// Returns: research-only, refusal or ordered launch instructions for the callback adapter.
pub(super) fn plan(launch: Launch) -> Value {
    eprintln!("launch=<private>");
    let kind = launch.kind.as_str();
    let result = if let Some(message) = missing_prompt(&launch) {
        json!({"error":message})
    } else if launch.research && !launch.present {
        json!({"research":true})
    } else {
        let codex = matches!(kind, "codex" | "openrouter" | "nvidia");
        let title = match kind {
            _ if launch.commit => "raw",
            _ if codex && launch.probe => "probe",
            "grok" if launch.resume => "none",
            _ if !launch.present => "none",
            _ => "summary",
        };
        let goal = match kind {
            "cline" if (launch.goal || launch.research) && !launch.no_goal => "force",
            "cline" => "skip",
            "antigravity" | "grok" if !launch.present => "skip",
            _ => "default",
        };
        let skill = match kind {
            _ if !launch.commit => "none",
            "grok" | "cline" | "claude" => "claude",
            _ => "codex",
        };
        json!({
            "title": title, "goal": goal, "skill": skill,
            "recursive": kind == "claude" && launch.recursive,
            "night_first": codex || matches!(kind, "claude" | "antigravity" | "vibe"),
            "priority": kind == "codex" && launch.command == "cx" && !launch.commit && !launch.pinned,
        })
    };
    eprintln!("result=<private launch plan>");
    result
}

/// Identify fresh OpenCode goals requiring a pinned session before launch.
/// Parameters: prompt - annotated prompt; resume - continuation mode.
/// Returns: whether the first token requests a fresh goal.
pub(super) fn pin_goal(prompt: &str, resume: bool) -> bool {
    eprintln!("prompt=<private> resume={resume}");
    let result = !resume && prompt.split(is_space).find(|s| !s.is_empty()) == Some("/goal");
    eprintln!("{result}");
    result
}
