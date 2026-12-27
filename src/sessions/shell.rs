//! Plan agent launches without reading credentials or running external commands.
use super::pane::join;
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "step", rename_all = "snake_case")]
pub enum Request {
    Join {
        command: Vec<String>,
    },
    Prompt {
        command: Vec<String>,
    },
    Probe {
        command: Vec<String>,
    },
    History {
        kind: String,
        command: Vec<String>,
    },
    Wrap {
        kind: String,
        kinds: Vec<String>,
        receiver: bool,
        enabled: bool,
        active: bool,
    },
    Direct {
        kind: String,
    },
    Child(Child),
    Runner {
        runner: String,
        tracker: String,
        token: String,
        marker: String,
        command: Vec<String>,
    },
    Status {
        code: i64,
    },
}

#[derive(Deserialize)]
pub struct Child {
    kind: String,
    command: Vec<String>,
    pid: u32,
    timestamp: u64,
    image_option: String,
    has_session: bool,
    probe: String,
    truthy: Vec<String>,
}

/// Find the last positional argument that is not a switch value or a control word.
/// Parameters: command - executable and arguments.
/// Returns: likely prompt or empty text.
fn prompt(command: &[String]) -> &str {
    eprintln!("command=<private>");
    let result = command
        .windows(2)
        .rev()
        .find_map(|pair| {
            let part = pair[1].as_str();
            let option = matches!(
                pair[0].as_str(),
                "--model" | "-m" | "--effort" | "--thinking" | "-c" | "--id"
            );
            (!option
                && !part.starts_with('-')
                && !matches!(part, "" | "resume" | "continue" | "bypassPermissions"))
            .then_some(part)
        })
        .unwrap_or("");
    eprintln!("result=<redacted>");
    result
}

/// Stop parsing switches before literal prompt arguments.
/// Parameters: command - executable and arguments.
/// Returns: arguments before the separator and whether they contain a help or version request.
fn options(command: &[String]) -> (&[String], bool) {
    eprintln!("command=<private>");
    let args = command.get(1..).unwrap_or_default();
    let switches = args.split(|arg| arg == "--").next().unwrap_or_default();
    let probe = switches
        .iter()
        .any(|arg| matches!(arg.as_str(), "--help" | "-h" | "--version" | "-V"));
    eprintln!("switches=<private> probe={probe}");
    (switches, probe)
}

/// Choose terminal history settings while preserving explicit renderer choices.
/// Parameters: kind - provider; command - original arguments.
/// Returns: replacement command if needed, environment defaults and theme selection.
fn history(kind: &str, mut command: Vec<String>) -> Value {
    eprintln!("kind={kind} command=<private>");
    let (args, probe) = options(&command);
    let mut defaults = Vec::new();
    let mut env = json!({});
    let mut theme = false;
    if !command.is_empty() && !probe {
        let has = |name| args.iter().any(|arg| arg == name);
        match kind {
            "qwen" | "api" | "openrouter" | "nvidia" => {
                defaults.extend(["-c", "tui.terminal_resize_reflow_max_rows=2147483647"])
            }
            "grok" if !has("-p") && !has("--print") => {
                if !has("--minimal") && !has("--fullscreen") {
                    defaults.push("--minimal");
                }
                if !has("--no-alt-screen") {
                    defaults.push("--no-alt-screen");
                }
            }
            "claude" => {
                env = json!({"CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN":"1", "CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL":"1"})
            }
            "opencode" => theme = args.first().is_some_and(|arg| arg == "--standalone"),
            _ => {}
        }
    }
    let replacement = if command.is_empty() || probe || kind == "opencode" {
        None
    } else {
        command.splice(1..1, defaults.into_iter().map(String::from));
        Some(command)
    };
    eprintln!("replacement=<private> env={env} theme={theme}");
    json!([replacement, env, theme])
}

/// Identify providers with tracker-owned start and finish events.
/// Parameters: kind - runtime key.
/// Returns: whether the dispatcher brackets this child.
fn tracked(kind: &str) -> bool {
    eprintln!("kind={kind}");
    let result = matches!(
        kind,
        "claude" | "cline" | "grok" | "opencode" | "vibe" | "antigravity"
    );
    eprintln!("{result}");
    result
}

/// Prevent direct launches from re-entering the installed dispatcher.
/// Parameters: kind - runtime key.
/// Returns: direct-launch overrides only.
fn direct(kind: &str) -> Value {
    eprintln!("kind={kind}");
    let mut result = json!({});
    if tracked(kind) {
        result["ACC_RAW_LAUNCH"] = json!("1");
        if kind == "vibe" {
            result["ACC_VIBE_SESSION_ID"] = json!("");
        }
    }
    eprintln!("{result}");
    result
}

/// Plan process registration and provider-specific child setup.
/// Parameters: child - launch facts without the process environment.
/// Returns: project requirement, child markers, cleanup and launch mode.
fn child_plan(child: Child) -> Value {
    eprintln!("child=<private>");
    let kind = child.kind.as_str();
    let skip_root = kind == "codex" && child.truthy.contains(&strip(&child.probe).to_lowercase());
    let mut env = json!({});
    if tracked(kind) {
        let token = format!("{kind}-{}-{}", child.pid, child.timestamp);
        env["ACC_RUN_ID"] = json!(token);
        env["ATTS_LIFECYCLE_TRACKED"] = json!("1");
        if kind == "grok" {
            env["ACC_GROK_WRAPPER_RUN_ID"] = json!(token);
        }
    }
    let antigravity = kind == "antigravity";
    let result = json!({
        "require_root": !skip_root, "env": env, "clean_hub":kind=="cline",
        "clear_session": antigravity && !child.has_session,
        "images": antigravity && child.command.get(1).is_some_and(|arg| arg.starts_with(&child.image_option)),
        "marker":antigravity, "pid":child.pid,
        "command":join(&child.command)
    });
    eprintln!("result=<private child plan>");
    result
}

/// Route typed requests from the shell adapter.
/// Parameters: request - decoded launch operation.
/// Returns: requested decision or private arguments.
pub(super) fn answer(request: Request) -> Value {
    eprintln!("request=<private>");
    let result = match request {
        Request::Join { command } => json!(join(&command)),
        Request::Prompt { command } => json!(prompt(&command)),
        Request::Probe { command } => json!(options(&command).1),
        Request::History { kind, command } => history(&kind, command),
        Request::Wrap {
            kind,
            kinds,
            receiver,
            enabled,
            active,
        } => json!(kinds.contains(&kind) && (receiver || (enabled && !active))),
        Request::Direct { kind } => direct(&kind),
        Request::Child(child) => child_plan(child),
        Request::Runner {
            runner,
            tracker,
            token,
            marker,
            command,
        } => {
            let mut args = vec![runner, tracker, token, marker];
            args.extend(command);
            json!(args)
        }
        Request::Status { code } => json!(if code < 0 { 128 - code } else { code }),
    };
    eprintln!("result=<private launch decision>");
    result
}
