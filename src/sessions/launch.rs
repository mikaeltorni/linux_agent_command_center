//! Locate initial prompts and prepare provider session identities and model options.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};

type Args = Vec<String>;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Exec(super::pane::Exec),
    Persistent {
        command: Args,
    },
    Create {
        name: String,
        project: String,
        command: Args,
        history: u64,
    },
    Prompt {
        command: Args,
    },
    Prepare {
        command: Args,
        kind: String,
    },
    Assigned {
        command: Args,
        kind: String,
        hook: String,
    },
    Model {
        command: Args,
        kind: String,
        model: String,
        managed: bool,
    },
}

/// Locate the first separator or final positional prompt, skipping option values.
/// Parameters: command - executable followed by launch options and an optional prompt.
/// Returns: prompt boundary or None when every argument is persistent.
fn prompt(command: &[String]) -> Option<usize> {
    eprintln!("command=<redacted>");
    let boundary = (1..command.len())
        .find(|&i| command[i] == "--")
        .or_else(|| {
            (1..command.len()).rev().find_map(|i| {
                let item = command[i].as_str();
                if item.starts_with('-')
                    || matches!(item, "" | "resume" | "continue" | "bypassPermissions")
                {
                    return None;
                }
                match command[i - 1].as_str() {
                    "--prompt" => Some(i - 1),
                    "--model" | "-m" | "--effort" | "--thinking" | "-c" | "--config" | "--id"
                    | "--permission-mode" | "--session-id" | "--variant" | "--session" => None,
                    _ => Some(i),
                }
            })
        });
    eprintln!("{boundary:?}");
    boundary
}

/// Read the first explicit provider conversation identifier.
/// Parameters: command - launch arguments, kind - provider name.
/// Returns: trimmed value, including explicit empty values, or None when absent.
fn explicit<'a>(command: &'a [String], kind: &str) -> Option<&'a str> {
    eprintln!("command=<redacted> kind={kind}");
    let flag = match kind {
        "claude" => Some("--session-id"),
        "opencode" => Some("--session"),
        _ => None,
    };
    let value = flag.and_then(|flag| {
        command
            .windows(2)
            .find(|pair| pair[0] == flag)
            .map(|pair| strip(&pair[1]))
    });
    eprintln!("result=<redacted identifier>");
    value
}

/// Choose whether the launch needs a new Claude ID before the original prompt.
/// Parameters: command - original arguments, kind - provider name.
/// Returns: existing ID and optional insertion index for a newly allocated ID.
fn prepare(command: &[String], kind: &str) -> Value {
    eprintln!("command=<redacted> kind={kind}");
    let mut id = "";
    let mut insertion = None;
    if kind == "claude" {
        if let Some(value) = explicit(command, kind) {
            id = value;
        } else if !command.iter().any(|arg| {
            matches!(
                arg.as_str(),
                "--continue" | "-c" | "--resume" | "-r" | "--fork-session"
            )
        }) {
            insertion = Some(prompt(command).unwrap_or(command.len()));
        }
    }
    eprintln!("result=(<redacted identifier>, {insertion:?})");
    json!([id, insertion])
}

/// Resolve the stored identity with the OpenCode hook fallback.
/// Parameters: command - saved launch arguments, kind - provider name, hook - saved hook identifier.
/// Returns: native identifier or an empty string.
pub(super) fn assigned<'a>(command: &'a [String], kind: &str, hook: &'a str) -> &'a str {
    eprintln!("command=<redacted> kind={kind} hook=<redacted>");
    let id = explicit(command, kind)
        .filter(|id| !id.is_empty())
        .unwrap_or_else(|| if kind == "opencode" { strip(hook) } else { "" });
    eprintln!("result=<redacted identifier>");
    id
}

/// Check whether the OpenCode launcher reads its model from the environment.
/// Parameters: kind - provider; command - saved launch arguments.
/// Returns: whether to preserve the command and update the environment.
pub(super) fn fullscreen(kind: &str, command: &[String]) -> bool {
    eprintln!("kind={kind} command=<redacted>");
    let result =
        kind == "opencode" && !matches!(command.get(1).map(String::as_str), Some("mini" | "run"));
    eprintln!("{result}");
    result
}

/// Replace a model or insert its option before the initial prompt.
/// Parameters: command - original arguments, kind - provider, model - observed model,
/// managed - whether the wrapper or an unknown provider owns model choice.
/// Returns: updated command, preserving wrapper and full-screen OpenCode choices.
pub(super) fn with_model(mut command: Args, kind: &str, model: String, managed: bool) -> Args {
    eprintln!("command=<redacted> kind={kind} model={model} managed={managed}");
    let fullscreen = fullscreen(kind, &command);
    if !managed && !fullscreen && !model.is_empty() {
        if let Some(index) = command
            .windows(2)
            .position(|pair| matches!(pair[0].as_str(), "--model" | "-m"))
        {
            command[index + 1] = model;
        } else {
            let flag = if matches!(kind, "claude" | "cline" | "opencode") {
                "--model"
            } else {
                "-m"
            };
            let index = prompt(&command).unwrap_or(command.len());
            command.splice(index..index, [flag.to_owned(), model]);
        }
    }
    eprintln!("result=<redacted argv>");
    command
}

/// Route converted launch requests to the shared option and identity owners.
/// Parameters: operation - typed launch request.
/// Returns: native response including an empty event list.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<redacted launch>");
    let result = match operation {
        Operation::Exec(request) => json!(super::pane::exec(request)),
        Operation::Persistent { command } => json!(super::pane::persistent(&command)),
        Operation::Create {
            name,
            project,
            command,
            history,
        } => super::pane::create(&name, &project, &command, history),
        Operation::Prompt { command } => json!(prompt(&command).map_or(-1, |i| i as i64)),
        Operation::Prepare { command, kind } => prepare(&command, &kind),
        Operation::Assigned {
            command,
            kind,
            hook,
        } => json!(assigned(&command, &kind, &hook)),
        Operation::Model {
            command,
            kind,
            model,
            managed,
        } => json!(with_model(command, &kind, model, managed)),
    };
    eprintln!("result=<redacted launch>");
    json!({"result":result,"events":[]})
}
