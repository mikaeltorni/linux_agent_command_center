//! Registry reference resolution, terminal probes and worktree inputs.

use super::{get, list, text, Row};
use regex::Regex;
use serde::Deserialize;
use serde_json::{json, Value};
use std::io;
use std::path::PathBuf;

#[derive(Deserialize)]
#[serde(tag = "probe", rename_all = "snake_case")]
pub enum Probe {
    Replay {
        runtime: String,
        bound: Option<String>,
        transcript: PathBuf,
        turn: Option<String>,
        requested: i64,
        boot: i64,
        saved: Option<i64>,
    },
    Outcome {
        state: String,
        completed: i64,
        boot: i64,
        now: i64,
        saved: bool,
    },
    WorktreeText {
        found: bool,
        body: Option<String>,
    },
    Lookup {
        root: PathBuf,
        reference: String,
        allow_id: bool,
    },
    Receiver {
        pane: String,
        attached: bool,
        expired: bool,
    },
    ActiveWindow {
        output: String,
    },
    KittyTitle {
        output: String,
    },
    Worktrees {
        entry: Row,
    },
}

/// Select a registry row by ID when allowed, then by exact tmux name in activity order.
/// Parameters: root - registry directory, reference - registry ID or name, allow_id - try ID first.
/// Returns: normalized session, null for no match, or registry read error.
fn lookup(root: PathBuf, reference: String, allow_id: bool) -> io::Result<Value> {
    eprintln!(
        "root={} reference=<redacted> allow_id={allow_id}",
        root.display()
    );
    let wanted = crate::pytext::strip(&reference);
    let mut result = Value::Null;
    if !wanted.is_empty() {
        if allow_id {
            result = get(&root, wanted)?.map_or(Value::Null, Value::Object);
        }
        if result.is_null() || result.as_object().is_some_and(Row::is_empty) {
            result = list(&root)?
                .into_iter()
                .find(|row| row["tmux_name"] == wanted)
                .unwrap_or_default();
        }
    }
    eprintln!("result=<redacted session>");
    Ok(result)
}

/// Decode an active window ID or Kitty's quoted title from xprop.
/// Parameters: output - xprop response, active - whether querying the root window.
/// Returns: nonzero window ID or escaped title, empty when unavailable.
fn property(output: &str, active: bool) -> String {
    eprintln!("output=<redacted window> active={active}");
    let result = if active {
        Regex::new(r"window id # (0x[0-9a-fA-F]+)")
            .unwrap()
            .captures(output)
            .filter(|c| c[1][2..].contains(|ch| ch != '0'))
            .map(|c| c[1].to_owned())
    } else {
        Regex::new(r"WM_CLASS\(STRING\) = (.*)")
            .unwrap()
            .captures(output)
            .filter(|c| {
                Regex::new(r#""([^"]*)""#)
                    .unwrap()
                    .captures_iter(&c[1])
                    .any(|name| name[1].to_lowercase().contains("kitty"))
            })
            .and_then(|_| {
                Regex::new(r#"_NET_WM_NAME\((?:UTF8_STRING|STRING)\) = "(.*)""#)
                    .unwrap()
                    .captures(output)
            })
            .map(|c| c[1].to_owned())
    }
    .unwrap_or_default();
    eprintln!("result=<redacted property>");
    result
}

/// Interpret a receiver sample or prepare a registry lookup.
/// Parameters: probe - decoded observation or reference.
/// Returns: probe result or registry read error.
pub fn run(probe: Probe) -> io::Result<Value> {
    eprintln!("probe=<redacted session>");
    let result = match probe {
        Probe::Replay {
            runtime,
            bound,
            transcript,
            turn,
            requested,
            boot,
            saved,
        } => replay(
            &runtime,
            bound.as_deref(),
            transcript,
            turn.as_deref(),
            requested,
            boot,
            saved,
        ),
        Probe::Outcome {
            state,
            completed,
            boot,
            now,
            saved,
        } => outcome(&state, completed, boot, now, saved),
        Probe::WorktreeText { found, body } => worktree_text(found, body),
        Probe::Lookup {
            root,
            reference,
            allow_id,
        } => lookup(root, reference, allow_id)?,
        Probe::Receiver {
            pane,
            attached,
            expired,
        } => if pane.contains("Usage limit reached") {
            "usage_limited"
        } else if !expired {
            "waiting"
        } else if attached {
            "ready"
        } else {
            "detached"
        }
        .into(),
        Probe::ActiveWindow { output } => property(&output, true).into(),
        Probe::KittyTitle { output } => property(&output, false).into(),
        Probe::Worktrees { entry } => {
            let runtime = text(&entry, "runtime_session_id");
            let project = text(&entry, "project_path");
            let kind = text(&entry, "kind");
            let home = entry
                .get("launch_env")
                .and_then(|env| env["CODEX_HOME"].as_str())
                .unwrap_or_default();
            if runtime.is_empty() || project.is_empty() {
                Value::Null
            } else {
                json!([
                    if kind.is_empty() { "codex" } else { kind },
                    runtime,
                    project,
                    home
                ])
            }
        }
    };
    eprintln!("result=<redacted probe>");
    Ok(result)
}

/// Check a preboot turn against the native replay receipt for this conversation.
/// Parameters: runtime - reported ID; bound - registry ID; transcript - native folder; turn - requested turn;
/// requested - request timestamp; boot - boot boundary; saved - request timestamp of the last completion.
/// Returns: null for unrelated evidence or whether the recorded end needs shutdown verification.
fn replay(
    runtime: &str,
    bound: Option<&str>,
    transcript: PathBuf,
    turn: Option<&str>,
    requested: i64,
    boot: i64,
    saved: Option<i64>,
) -> Value {
    eprintln!("runtime=<redacted> bound=<redacted> transcript=<redacted> turn=<redacted> requested={requested} boot={boot} saved={saved:?}");
    let eligible = bound == Some(runtime)
        && transcript.is_absolute()
        && transcript.file_name().and_then(|name| name.to_str()) == Some(runtime)
        && turn.is_some_and(|id| !id.is_empty())
        && (1..boot).contains(&requested);
    let result = eligible
        .then(|| transcript.join("recovery-attempts.json"))
        .and_then(|path| std::fs::File::open(path).ok())
        .filter(|file| {
            file.metadata()
                .and_then(|meta| meta.modified())
                .ok()
                .and_then(|time| time.duration_since(std::time::UNIX_EPOCH).ok())
                .is_some_and(|age| age.as_nanos() >= boot as u128)
        })
        .and_then(|file| serde_json::from_reader::<_, Value>(file).ok())
        .filter(|receipt| receipt["turnId"].as_str() == turn)
        .map_or(Value::Null, |_| Value::Bool(saved == Some(requested)));
    eprintln!("{result}");
    result
}

/// Select the side effect for a verified native replay.
/// Parameters: state - observed turn state; completed - finish epoch; boot - boot epoch; now - observation epoch;
/// saved - whether a shutdown checkpoint must be reopened.
/// Returns: action and optional finish time in seconds.
fn outcome(state: &str, completed: i64, boot: i64, now: i64, saved: bool) -> Value {
    eprintln!("state={state} completed={completed} boot={boot} now={now} saved={saved}");
    let result = match state {
        "complete" if (boot..=now).contains(&completed) => {
            json!(["finish", completed as f64 / 1e9])
        }
        "open" if saved => json!(["reopen", null]),
        "open" => json!(["resume", null]),
        _ => json!(["ignore", null]),
    };
    eprintln!("{result}");
    result
}

/// Distinguish a missing session, failed query and empty worktree list.
/// Parameters: found - whether a session matched; body - query text or absent on I/O error.
/// Returns: trimmed worktree rows or a status message.
fn worktree_text(found: bool, body: Option<String>) -> Value {
    eprintln!("found={found} body=<redacted>");
    let result = match (found, body.as_deref().map(crate::pytext::strip)) {
        (false, _) => "No ACC session matches the focused window.",
        (_, None) => "Could not list worktrees.",
        (_, Some("")) => "No linked worktrees.",
        (_, Some(text)) => text,
    };
    eprintln!("result=<redacted worktrees>");
    result.into()
}
