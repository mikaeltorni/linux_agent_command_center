//! Rebuild interactive provider commands without replaying saved prompts.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

type Args = Vec<String>;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Repair { command: Args },
    Cline { command: Args },
    Claude { command: Args },
    Antigravity { command: Args, images: String },
    Vibe { command: Args, exact: bool },
    Resume(Resume),
}

#[derive(Deserialize)]
pub struct Resume {
    prefix: Args,
    kind: String,
    id: String,
    path: String,
    prompt: String,
    codex_style: bool,
    wrapper_model: bool,
    effort: Option<String>,
}

/// Dispatch decoded restore requests.
/// Parameters: operation - provider action and saved arguments.
/// Returns: normalized arguments and any selected conversation metadata.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<redacted restore request>");
    let result = match operation {
        Operation::Repair { command } => json!(repair(command)),
        Operation::Cline { command } => cline(command),
        Operation::Claude { command } => claude(command),
        Operation::Antigravity { command, images } => antigravity(command, &images),
        Operation::Vibe { command, exact } => json!(vibe(command, exact)),
        Operation::Resume(request) => json!(resume(request)),
    };
    eprintln!("result=<redacted argv>");
    json!({"result":result,"events":[]})
}

/// Recover executables displaced by a historical model override.
/// Parameters: command - saved launch arguments.
/// Returns: reordered arguments when an executable follows leading flags.
fn repair(mut command: Args) -> Args {
    eprintln!("command=<redacted>");
    if command.first().is_some_and(|s| s.starts_with('-')) {
        if let Some(i) = (1..command.len()).find(|&i| {
            !command[i].starts_with('-')
                && !matches!(
                    command[i - 1].as_str(),
                    "--model"
                        | "-m"
                        | "--effort"
                        | "--thinking"
                        | "-c"
                        | "--id"
                        | "--prompt"
                        | "--permission-mode"
                        | "--session-id"
                        | "--variant"
                        | "--session"
                )
        }) {
            command[..=i].rotate_right(1);
        }
    }
    eprintln!("result=<redacted argv>");
    command
}

/// Normalize Cline storage options and detach its session selector.
/// Parameters: command - Cline executable and arguments.
/// Returns: normalized command and selected storage values.
pub(super) fn cline(command: Args) -> Value {
    eprintln!("command=<redacted>");
    let mut args = command.into_iter().peekable();
    let mut prefix: Args = args.next().into_iter().collect();
    let mut options = BTreeMap::new();
    while let Some(arg) = args.next() {
        if arg == "--" {
            prefix.push(arg);
            prefix.extend(args);
            break;
        }
        let (key, joined) = arg
            .split_once('=')
            .map_or((arg.as_str(), None), |(k, v)| (k, Some(v.to_owned())));
        let flag = if key == "-c" { "--cwd" } else { key };
        if matches!(flag, "--config" | "--data-dir" | "--cwd" | "--id") {
            let value = joined.or_else(|| args.next_if(|v| !v.starts_with('-')));
            if let Some(v) = value.filter(|v| !v.is_empty()) {
                options.insert(flag.to_owned(), strip(&v).to_owned());
                if flag != "--id" {
                    prefix.push(format!("{flag}={v}"));
                }
                continue;
            }
        }
        if flag != "--id" {
            prefix.push(arg);
        }
    }
    eprintln!("result=<redacted argv and options>");
    json!([prefix, options])
}

/// Check Claude's exact session identifier format.
/// Parameters: id - proposed conversation selector.
/// Returns: whether all five hexadecimal groups have UUID lengths.
fn uuid(id: &str) -> bool {
    eprintln!("id=<redacted>");
    let valid = id.split('-').map(str::len).eq([8, 4, 4, 4, 12])
        && id.bytes().all(|b| b == b'-' || b.is_ascii_hexdigit());
    eprintln!("{valid}");
    valid
}

/// Extract the first exact Claude selector unless forking.
/// Parameters: command - saved Claude launch.
/// Returns: remaining arguments and detached identifier.
pub(super) fn claude(mut command: Args) -> Value {
    eprintln!("command=<redacted>");
    let mut id = String::new();
    let end = command
        .iter()
        .enumerate()
        .skip(1)
        .find(|(_, s)| *s == "--")
        .map_or(command.len(), |(i, _)| i);
    if !command[..end].iter().skip(1).any(|s| s == "--fork-session") {
        for i in 1..end {
            let arg = &command[i];
            let (flag, value, count) = arg.split_once('=').map_or_else(
                || {
                    (
                        arg.as_str(),
                        command[..end].get(i + 1).map_or("", String::as_str),
                        2,
                    )
                },
                |(k, v)| (k, v, 1),
            );
            if matches!(flag, "--resume" | "-r") {
                if uuid(value) {
                    id = value.to_owned();
                    command.drain(i..i + count);
                }
                break;
            }
        }
    }
    eprintln!("result=<redacted argv and id>");
    json!([command, id])
}

/// Preserve only interactive Antigravity options.
/// Parameters: command - original arguments, images - startup attachment flag.
/// Returns: reusable prefix and final conversation selector.
pub(super) fn antigravity(command: Args, images: &str) -> Value {
    eprintln!("command=<redacted> images={images}");
    let mut args = command.into_iter();
    let mut prefix: Args = args.next().into_iter().collect();
    let mut selected = String::new();
    while let Some(arg) = args.next() {
        if arg == "--" || !arg.starts_with('-') {
            break;
        }
        let (flag, joined) = arg
            .split_once('=')
            .map_or((arg.as_str(), None), |(k, v)| (k, Some(v)));
        let selector = matches!(flag, "--conversation" | "--resume" | "-r");
        let startup = flag == images
            || matches!(
                flag,
                "--prompt-interactive"
                    | "-i"
                    | "--prompt"
                    | "--print"
                    | "-p"
                    | "--input-format"
                    | "--output-format"
                    | "--json-schema"
                    | "--print-timeout"
            );
        let valued = selector
            || startup
            || matches!(
                flag,
                "--add-dir"
                    | "--agent"
                    | "--effort"
                    | "--log-file"
                    | "--mode"
                    | "--model"
                    | "--project"
                    | "--settings"
                    | "-m"
            );
        let next = if valued && joined.is_none() {
            args.next()
        } else {
            None
        };
        if selector {
            selected = joined.map(str::to_owned).or(next).unwrap_or_default();
        } else if !startup
            && !matches!(
                flag,
                "--continue" | "-c" | "--new-project" | "--disable-slash-commands"
            )
        {
            prefix.push(arg);
            prefix.extend(next);
        }
    }
    eprintln!("result=<redacted argv and id>");
    json!([prefix, selected])
}

/// Drop Vibe startup prompts and avoid creating another worktree on exact resume.
/// Parameters: command - saved launch arguments, exact - whether the native conversation is known.
/// Returns: persistent interactive arguments.
fn vibe(command: Args, exact: bool) -> Args {
    eprintln!("command=<redacted> exact={exact}");
    let mut args = command.into_iter().peekable();
    let mut prefix: Args = args.next().into_iter().collect();
    while let Some(arg) = args.next() {
        if arg == "--" {
            break;
        }
        if !arg.starts_with('-') {
            continue;
        }
        let flag = arg.split('=').next().unwrap();
        if flag.starts_with("-p") && flag != "-p" {
            continue;
        }
        let omit = matches!(
            flag,
            "-c" | "--continue" | "--resume" | "-p" | "--prompt" | "--prompt-file"
        ) || exact && flag == "--worktree";
        let required = matches!(
            flag,
            "--workdir"
                | "--output"
                | "--max-turns"
                | "--max-price"
                | "--max-tokens"
                | "--time-limit"
                | "--prompt-file"
                | "--system-prompt-file"
                | "--output-dir"
                | "--agent"
                | "--approval-policy"
                | "--model"
                | "--thinking"
                | "--enabled-tools"
                | "--disabled-tools"
                | "--add-dir"
                | "--agent-socket"
        );
        let optional = matches!(flag, "--resume" | "-p" | "--prompt" | "--worktree");
        let value = if flag == arg && (required || optional) {
            args.next_if(|v| v != "--" && (required || !v.starts_with('-')))
        } else {
            None
        };
        if !omit {
            prefix.push(arg);
            prefix.extend(value);
        }
    }
    eprintln!("result=<redacted argv>");
    prefix
}

/// Remove options whose values will be supplied by the resumed session.
/// Parameters: args - existing prefix, flags - options consuming one value.
/// Returns: remaining arguments.
fn without(args: Args, flags: &[&str]) -> Args {
    eprintln!("args=<redacted> flags={flags:?}");
    let mut iter = args.into_iter();
    let mut result = Vec::new();
    while let Some(arg) = iter.next() {
        if flags.contains(&arg.as_str()) {
            iter.next();
        } else {
            result.push(arg);
        }
    }
    eprintln!("result=<redacted argv>");
    result
}

/// Replace split and joined Codex reasoning overrides.
/// Parameters: prefix - static arguments, effort - recognized live selection.
/// Returns: arguments carrying one current effort override.
fn set_effort(prefix: Args, effort: &str) -> Args {
    eprintln!("prefix=<redacted> effort={effort}");
    let mut iter = prefix.into_iter();
    let mut result: Args = iter.next().into_iter().collect();
    while let Some(arg) = iter.next() {
        let (key, joined) = arg
            .split_once('=')
            .map_or((arg.as_str(), None), |(k, v)| (k, Some(v)));
        if matches!(key, "-c" | "--config") {
            let next = if joined.is_none() { iter.next() } else { None };
            if joined
                .or(next.as_deref())
                .and_then(|v| v.split_once('='))
                .is_some_and(|(k, _)| strip(k) == "model_reasoning_effort")
            {
                continue;
            }
            result.push(arg);
            result.extend(next);
        } else {
            result.push(arg);
        }
    }
    let value = if effort == "default" { "none" } else { effort };
    result.extend(["-c".into(), format!("model_reasoning_effort=\"{value}\"")]);
    eprintln!("result=<redacted argv>");
    result
}

/// Choose interactive arguments for a continuation turn.
/// Parameters: command - resume prefix, kind - provider.
/// Returns: None.
fn interactive(command: &mut Args, kind: &str) {
    eprintln!("command=<redacted> kind={kind}");
    command.retain(|arg| match kind {
        "grok" => !matches!(
            arg.as_str(),
            "--single" | "--single-turn" | "-p" | "--print"
        ),
        "claude" => !matches!(arg.as_str(), "-p" | "--print" | "--fork-session"),
        "opencode" => arg != "--no-mini" && !arg.starts_with("--mini=false"),
        _ => true,
    });
    eprintln!("None");
}

/// Build the complete native resume command.
/// Parameters: request - prepared provider prefix, selector and optional continuation.
/// Returns: executable arguments or an empty list for a missing prefix.
fn resume(request: Resume) -> Args {
    eprintln!("request=<redacted>");
    let Resume {
        prefix: mut command,
        kind,
        id,
        path,
        prompt,
        codex_style,
        wrapper_model,
        effort,
    } = request;
    if codex_style {
        command = without(command, &["--image", "-i"]);
    }
    if wrapper_model {
        command = without(command, &["--model", "-m"]);
    }
    if kind == "claude" {
        command = without(command, &["--session-id"]);
    }
    if command.is_empty() {
        eprintln!("[]");
        return command;
    }
    if let Some(value) = effort {
        command = set_effort(command, &value);
    }
    if !prompt.is_empty() {
        interactive(&mut command, &kind);
    }
    let exact = !id.is_empty();
    let continuation = exact && !prompt.is_empty();
    let selector = match kind.as_str() {
        "grok" | "opencode" | "antigravity" if !exact => Some("--continue"),
        "grok" | "claude" | "vibe" => Some("--resume"),
        "cline" => exact.then_some("--id"),
        "opencode" => Some("--session"),
        "antigravity" => Some("--conversation"),
        _ => {
            if kind == "codex" && continuation {
                command.extend(["-c".into(), "auto_resume_on_usage_limit=true".into()]);
            }
            if codex_style && !path.is_empty() {
                command.extend(["--cd".into(), path]);
            }
            Some("resume")
        }
    };
    command.extend(selector.map(str::to_owned));
    if exact {
        command.push(id);
    }
    if continuation {
        if kind == "cline" {
            if !command.iter().any(|v| matches!(v.as_str(), "-i" | "--tui")) {
                command.push("-i".into());
            }
        } else {
            if kind == "grok"
                || (kind == "opencode" && command.get(1).map(String::as_str) != Some("run"))
            {
                command.push("--prompt".into());
            } else if kind == "antigravity" {
                command.push("--prompt-interactive".into());
            }
            command.push(prompt);
        }
    }
    eprintln!("result=<redacted argv>");
    command
}
