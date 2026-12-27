//! Assemble persistent terminal commands without running a shell or accessing the desktop.
use crate::pyjson;
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::PathBuf;

#[derive(Deserialize)]
pub struct Exec {
    tracker: String,
    kind: String,
    project: String,
    env: Value,
    command: Vec<String>,
}

/// Build the dispatcher command with a stable environment and the early Antigravity state override.
/// Parameters: request - provider, project, launch environment and native arguments.
/// Returns: argument vector for the pane dispatcher.
pub(super) fn exec(mut request: Exec) -> Vec<String> {
    eprintln!("request=<redacted launch>");
    let mut args = Vec::new();
    if request.kind == "antigravity" {
        if let Some(root) = request
            .env
            .get("ACC_TRACKER_STATE_DIR")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
        {
            args.extend(["env".into(), format!("ACC_TRACKER_STATE_DIR={root}")]);
        }
    }
    request.env.sort_all_objects();
    args.extend([
        request.tracker,
        "session-exec".into(),
        "--kind".into(),
        request.kind,
        "--project".into(),
        request.project,
        "--env-json".into(),
        pyjson::dumps(&request.env, None, true),
    ]);
    args.extend(request.command);
    eprintln!("result=<redacted argv>");
    args
}

/// Quote a shell word using the same safe ASCII set as Python shlex.quote.
/// Parameters: word - single literal argument.
/// Returns: shell representation preserving the argument exactly.
pub(super) fn quote(word: &str) -> String {
    eprintln!("word=<redacted>");
    let result = if !word.is_empty()
        && word
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_@%+=:,./-".contains(&c))
    {
        word.to_owned()
    } else {
        format!("'{}'", word.replace('\'', r#"'"'"'"#))
    };
    eprintln!("result=<redacted word>");
    result
}

/// Render literal arguments for tracked commands and persistent terminal panes.
/// Parameters: command - executable and its arguments.
/// Returns: quoted shell command.
pub(super) fn join(command: &[String]) -> String {
    eprintln!("command=<private>");
    let inner = command
        .iter()
        .map(|arg| quote(arg))
        .collect::<Vec<_>>()
        .join(" ");
    eprintln!("inner=<private command>");
    inner
}

/// Leave a login shell in the pane after the agent exits.
/// Parameters: command - literal program arguments.
/// Returns: shell script displaying the exit status and reopening Bash.
pub(super) fn persistent(command: &[String]) -> String {
    eprintln!("command=<redacted>");
    let inner = join(command);
    let result = format!(
        r#"{inner}; acc_status=$?; printf '\n[acc] Agent exited (%s). Session kept open — pick it again in Super+S or press Ctrl-d to close.\n' "$acc_status"; exec bash -l"#
    );
    eprintln!("result=<redacted script>");
    result
}

/// Set history before the first pane exists and retain it on the new session.
/// Parameters: name - tmux session; project - working directory; command - dispatcher arguments;
/// history - maximum scrollback rows.
/// Returns: tmux invocation for a detached persistent agent.
pub(super) fn create(name: &str, project: &str, command: &[String], history: u64) -> Value {
    eprintln!("name={name} project={project} command=<redacted> history={history}");
    let limit = history.to_string();
    let result = json!([
        "tmux",
        "set-option",
        "-g",
        "history-limit",
        limit,
        ";",
        "new-session",
        "-d",
        "-s",
        name,
        "-c",
        project,
        "bash",
        "-lc",
        persistent(command),
        ";",
        "set-option",
        "-t",
        name,
        "remain-on-exit",
        "on",
        ";",
        "set-option",
        "-t",
        name,
        "history-limit",
        limit,
    ]);
    eprintln!("result=<redacted tmux argv>");
    result
}

#[derive(Deserialize)]
pub struct Desktop {
    home: PathBuf,
    uid: String,
    path: String,
    display: Option<String>,
    runtime: String,
    has_bus: bool,
}

/// Supply desktop defaults to a hotkey launch while preserving an explicitly empty display.
/// Parameters: settings - selected desktop variables and identity, without the full environment.
/// Returns: environment entries to apply before launching a terminal.
pub(super) fn desktop(settings: Desktop) -> Value {
    eprintln!("settings=<redacted desktop>");
    let mut path = settings.path;
    let local = settings.home.join(".local/bin");
    for folder in [
        local.to_string_lossy().as_ref(),
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
    ] {
        if !path.split(':').any(|p| p == folder) {
            path = if path.is_empty() {
                folder.into()
            } else {
                format!("{folder}:{path}")
            };
        }
    }
    let runtime = if settings.runtime.is_empty() {
        format!("/run/user/{}", settings.uid)
    } else {
        settings.runtime
    };
    let mut result = json!({"PATH": path, "DISPLAY": settings.display.as_deref().unwrap_or(":0"), "XDG_RUNTIME_DIR":runtime});
    let bus = PathBuf::from(runtime).join("bus");
    if !settings.has_bus && bus.exists() {
        result["DBUS_SESSION_BUS_ADDRESS"] = format!("unix:path={}", bus.display()).into();
    }
    eprintln!("result=<redacted desktop>");
    result
}

/// Choose a connected display for startup when no saved monitor was available.
/// Parameters: preferred - requested monitor; primary - desktop default; connected - live monitor numbers.
/// Returns: preferred, primary or lowest alternative to display one, if available.
pub(super) fn monitor(
    preferred: Option<i64>,
    primary: Option<i64>,
    mut connected: Vec<i64>,
) -> Option<i64> {
    eprintln!("preferred={preferred:?} primary={primary:?} connected={connected:?}");
    connected.retain(|number| *number != 1);
    let result = preferred
        .filter(|n| connected.contains(n))
        .or_else(|| primary.filter(|n| connected.contains(n)))
        .or_else(|| connected.into_iter().min());
    eprintln!("{result:?}");
    result
}
