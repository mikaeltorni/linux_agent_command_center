//! Plan recovery, attachment and asynchronous tracker launches.
use super::pane::{self, quote};
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "task", rename_all = "snake_case")]
pub enum Task {
    Open {
        live: bool,
        name: String,
        project: String,
        launch: pane::Exec,
    },
    Placement {
        saved: bool,
        route: bool,
        monitor: Option<i64>,
        current: bool,
    },
    Recovery {
        session: String,
        root: String,
        kind: String,
        runtime: String,
        login: bool,
        replace: bool,
        automatic: bool,
    },
    Pane {
        session: String,
        kind: String,
        bound: bool,
        tracker: String,
        project: String,
        style: bool,
        retry: bool,
        prompt: String,
    },
    Capture {
        tracker: String,
        kind: String,
        project: String,
        name: String,
        attempts: String,
        interval: String,
    },
    Reassert {
        session: String,
        tracker: String,
        delays: Vec<String>,
    },
    Attach {
        name: String,
        title: String,
        kind: String,
        hidden: String,
        positioned: bool,
    },
}

/// Prepare the tmux command and optional terminal placement flags.
/// Parameters: name - tmux target, title - displayed label, kind - harness,
/// hidden - session to hide on login, positioned - restore saved position.
/// Returns: shell command and terminal keyword arguments.
fn attach(name: String, title: String, kind: String, hidden: String, positioned: bool) -> Value {
    eprintln!("name={name} title=<redacted> kind={kind} hidden={hidden} positioned={positioned}");
    let target = quote(&name);
    let label = quote(&title);
    let command = format!(
        "tmux set-option -t {target} automatic-rename off 2>/dev/null || true; \
         tmux rename-window -t {target} {label} 2>/dev/null || true; \
         printf '\\033]2;%s\\007' {label}; exec tmux attach -t {target}"
    );
    let mut options = json!({"title":title,"kind":kind});
    if !hidden.is_empty() {
        options["hidden_startup_session_id"] = hidden.into();
    }
    if positioned {
        options["saved_position"] = true.into();
    }
    let result = json!([command, options]);
    eprintln!("result=<redacted attach>");
    result
}

/// Schedule cumulative title retries without interpolating paths or IDs into code.
/// Parameters: session - bookmark, tracker - executable path, delays - relative sleeps in seconds.
/// Returns: detached command, or null if no target exists.
fn reassert(session: String, tracker: String, delays: Vec<String>) -> Value {
    eprintln!("session={session} tracker={tracker} delays={delays:?}");
    let session = strip(&session);
    let result = if tracker.is_empty() || session.is_empty() {
        Value::Null
    } else {
        let script = r#"tracker=$1; session=$2; shift 2
for delay do
    sleep "$delay" || exit 1
    "$tracker" reassert-session-title "$session" || :
done"#;
        let mut args = vec![
            "/bin/sh".into(),
            "-c".into(),
            script.into(),
            "reassert".into(),
            tracker,
            session.into(),
        ];
        args.extend(delays);
        json!(args)
    };
    eprintln!("result=<redacted command>");
    result
}

/// Build the native conversation poller command for a named pane.
/// Parameters: tracker - executable, kind - harness, project - working directory,
/// name - tmux session, attempts - poll count, interval - delay between polls.
/// Returns: launch arguments or null for a missing tracker or target.
fn capture(
    tracker: String,
    kind: String,
    project: String,
    name: String,
    attempts: String,
    interval: String,
) -> Value {
    eprintln!("tracker={tracker} kind={kind} project={project} name={name} attempts={attempts} interval={interval}");
    let result = if tracker.is_empty() || name.is_empty() {
        Value::Null
    } else {
        json!([
            tracker,
            "capture-runtime-session-id",
            "--kind",
            kind,
            "--project",
            project,
            "--tmux-name",
            name,
            "--attempts",
            attempts,
            "--interval",
            interval
        ])
    };
    eprintln!("result=<redacted command>");
    result
}

/// Prepare either an inner command for creation or a complete live-pane replacement.
/// Parameters: live - replace an existing pane; name - tmux target; project - working directory; launch - session executor inputs.
/// Returns: replacement flag and arguments for the selected operation.
fn open(live: bool, name: String, project: String, launch: pane::Exec) -> Value {
    eprintln!("live={live} name=<private> project={project} launch=<redacted>");
    let inner = pane::exec(launch);
    let result = if live {
        json!([
            true,
            [
                "tmux",
                "respawn-pane",
                "-k",
                "-t",
                format!("={name}:0.0"),
                "-c",
                project,
                "bash",
                "-lc",
                pane::persistent(&inner)
            ]
        ])
    } else {
        json!([false, inner])
    };
    eprintln!("result=<redacted command>");
    result
}

/// Preserve a disconnected display fallback without passing a null monitor to a new terminal.
/// Parameters: saved - remembered display; route - request project placement; monitor - connected display index; current - attaching in place.
/// Returns: placement options or null to leave placement untouched.
fn placement(saved: bool, route: bool, monitor: Option<i64>, current: bool) -> Value {
    eprintln!("saved={saved} route={route} monitor={monitor:?} current={current}");
    let result = if !saved && !route {
        Value::Null
    } else if current || monitor.is_some() {
        json!({"saved_monitor":monitor})
    } else {
        json!({})
    };
    eprintln!("{result}");
    result
}

/// Select provider setup and manual transfer checks before login continuation.
/// Parameters: kind - provider; runtime - conversation; login - login continuation; replace - live replacement;
/// automatic - startup recovery; session - bookmark; root - tracker state directory.
/// Returns: provider setup, retry eligibility and environment overrides.
fn recovery(
    kind: String,
    runtime: String,
    login: bool,
    replace: bool,
    automatic: bool,
    session: String,
    root: String,
) -> Value {
    eprintln!("kind={kind} runtime=<private> login={login} replace={replace} automatic={automatic} session=<private> root={root}");
    let result = json!({
        "account": automatic && kind == "codex",
        "retry": kind == "vibe" && runtime.is_empty() && !login && !replace,
        "vibe": kind == "vibe",
        "env": if kind == "antigravity" {
            json!({"ACC_TRACKER_STATE_DIR":root,
                "ACC_ANTIGRAVITY_SESSION_ID":if runtime.is_empty() { "" } else { &session }})
        } else { json!({}) }
    });
    eprintln!("result=<redacted setup>");
    result
}

/// Choose recovery actions and prepare launch inputs for the host callbacks.
/// Parameters: task - typed recovery state or terminal request.
/// Returns: decisions, command arguments or null for a skipped launch.
pub fn plan(task: Task) -> Value {
    eprintln!("task=<redacted restore>");
    let result = match task {
        Task::Open {
            live,
            name,
            project,
            launch,
        } => open(live, name, project, launch),
        Task::Placement {
            saved,
            route,
            monitor,
            current,
        } => placement(saved, route, monitor, current),
        Task::Recovery {
            kind,
            runtime,
            login,
            replace,
            automatic,
            session,
            root,
        } => recovery(kind, runtime, login, replace, automatic, session, root),
        Task::Pane {
            session,
            kind,
            bound,
            tracker,
            project,
            style,
            retry,
            prompt,
        } => {
            let tracker = strip(&tracker);
            let vibe = (kind == "vibe").then_some(if bound { session.as_str() } else { "" });
            json!([
                vibe,
                if tracker.is_empty() {
                    "agent-command-center"
                } else {
                    tracker
                },
                if style { project.as_str() } else { "" },
                if retry {
                    "Continue the interrupted turn from where it stopped."
                } else {
                    prompt.as_str()
                }
            ])
        }
        Task::Capture {
            tracker,
            kind,
            project,
            name,
            attempts,
            interval,
        } => capture(tracker, kind, project, name, attempts, interval),
        Task::Reassert {
            session,
            tracker,
            delays,
        } => reassert(session, tracker, delays),
        Task::Attach {
            name,
            title,
            kind,
            hidden,
            positioned,
        } => attach(name, title, kind, hidden, positioned),
    };
    eprintln!("result=<redacted plan>");
    result
}
