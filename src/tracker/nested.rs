//! Recognizes hooks sent by an agent CLI that another tracked agent runs.

use super::{boot_id, scan, text, Object};
use crate::state::store;
use serde_json::Value;
use std::path::Path;
use std::{fs, io};

/// Hooks that act on the run in `ACC_RUN_ID`, which a nested CLI inherits.
const RUN_HOOKS: [&str; 6] = ["turn-start", "turn-input", "turn-complete", "title", "clarify", "announce"];

/// Tell whether a command is a hook that a nested CLI sent for the outer run.
///
/// Parameters: root - state folder; command - tracker command; token - outer run; pid - hook process.
/// Returns: whether the command must leave the run untouched, or why the table cannot be read.
pub fn is_nested_hook(root: &Path, command: &str, token: &str, pid: i32) -> io::Result<bool> {
    if token.is_empty() || !RUN_HOOKS.contains(&command) {
        return Ok(false);
    }
    let state = store::read(&root.join("state.json"))?;
    Ok(runs_inside_another_agent(pid, owner(&state, token)))
}

/// Read the wrapper process of a run. Runs from before a reboot have none.
///
/// Parameters: state - agent table; token - run.
/// Returns: its process identifier, 0 when unknown.
fn owner(state: &Object, token: &str) -> i32 {
    if text(state, "boot_id") != boot_id() {
        return 0;
    }
    let pid = state.get("agents").and_then(|agents| agents.get(token)).and_then(|agent| agent.get("pid"));
    pid.and_then(Value::as_i64).and_then(|pid| i32::try_from(pid).ok()).unwrap_or(0)
}

/// Tell whether a hook came from another CLI than the one the wrapper started.
///
/// A CLI below the wrapper is nested when another CLI started it. A CLI outside the
/// wrapper's process tree left the run and is always nested.
///
/// Parameters: pid - hook process; owner - wrapper process, 0 when unknown.
/// Returns: whether the hook came from a nested or detached CLI.
fn runs_inside_another_agent(pid: i32, owner: i32) -> bool {
    let mut seen = vec![pid];
    let mut commands = Vec::new();
    let mut current = scan::parent_and_start(pid).0;
    while current > 1 && !seen.contains(&current) {
        seen.push(current);
        commands.push(arguments(current));
        if current == owner {
            break;
        }
        current = scan::parent_and_start(current).0;
    }
    let mut parent = None;
    let mut count = 0;
    for command in commands.iter().rev() {
        let name = cli_name(command);
        if name.as_deref().is_some_and(|name| !is_helper(name, command, parent.as_deref())) {
            count += 1;
        }
        parent = name;
    }
    let detached = owner > 0 && !seen.contains(&owner);
    count > usize::from(!detached)
}

/// Read the arguments of a process.
///
/// Parameters: pid - process.
/// Returns: its non-empty arguments, none when it is gone.
fn arguments(pid: i32) -> Vec<String> {
    let raw = fs::read(format!("/proc/{pid}/cmdline")).unwrap_or_default();
    let parts = raw.split(|byte| *byte == 0).filter(|part| !part.is_empty());
    parts.map(|part| String::from_utf8_lossy(part).into_owned()).collect()
}

/// Name the product that a CLI program belongs to.
///
/// Parameters: name - program name.
/// Returns: the product, or None for other programs.
fn product(name: &str) -> Option<&str> {
    match name {
        "claude" | "grok" | "opencode" | "antigravity" | "cline" | "vibe" | "codex" => Some(name),
        "vibe-app-server" => Some("vibe"),
        "codex-native" => Some("codex"),
        "agy" => Some("antigravity"),
        _ => None,
    }
}

/// Tell whether a program runs a script given as its first argument.
///
/// Parameters: name - program name.
/// Returns: true for shells, Python, Node and Bun.
fn is_interpreter(name: &str) -> bool {
    matches!(name, "node" | "bun" | "bash" | "sh" | "dash")
        || name.strip_prefix("python").is_some_and(|version| version.chars().all(|c| c.is_numeric() || c == '.'))
}

/// Name the agent CLI that a command line runs, directly or through an interpreter.
///
/// Parameters: command - process arguments, or one rewritten process title.
/// Returns: the program name, or None for other programs.
fn cli_name(command: &[String]) -> Option<String> {
    let line = command.iter().take(2).map(String::as_str).collect::<Vec<_>>().join(" ");
    let names: Vec<_> = line
        .split_whitespace()
        .take(2)
        .map(|word| Path::new(word).file_name().unwrap_or_default().to_string_lossy())
        .collect();
    let name = match names.as_slice() {
        [interpreter, script] if is_interpreter(interpreter) => script,
        [name, ..] => name,
        [] => return None,
    };
    product(name).map(|_| name.to_string())
}

/// Tell a CLI's own launcher or server child from a second CLI.
///
/// Parameters: name - child CLI; command - its arguments; parent - CLI of the direct parent.
/// Returns: whether both processes belong to one CLI.
fn is_helper(name: &str, command: &[String], parent: Option<&str>) -> bool {
    parent.and_then(product) == product(name)
        && (matches!(name, "vibe-app-server" | "codex" | "codex-native" | "cline")
            || name == "opencode" && command.iter().skip(1).take(2).any(|word| word == "serve"))
}
