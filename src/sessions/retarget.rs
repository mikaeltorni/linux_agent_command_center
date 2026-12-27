//! Preserve the rollout and goal before publishing a changed Codex login.
use super::{change, goals, Row};
use crate::pytext::strip;
use crate::state::{expand_home, home_dir};
use crate::worktree::{git::resolve, Resolver, Session};
use serde::Deserialize;
use serde_json::Value;
use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

#[derive(Deserialize)]
pub struct Request {
    root: PathBuf,
    id: String,
    home: String,
    instance: String,
    expected: Option<String>,
    route_fields: Vec<String>,
}

/// Require the exact native thread when the startup priority would change accounts.
/// Parameters: row - current bookmark; expected - required startup thread, absent for manual switches.
/// Returns: validated native conversation or a refusal.
fn require_thread<'a>(row: &'a Row, expected: Option<&str>) -> io::Result<&'a str> {
    eprintln!("row=<redacted> expected=<redacted>");
    let thread = row
        .get("runtime_session_id")
        .and_then(Value::as_str)
        .unwrap_or("");
    if expected.is_some_and(|id| id.is_empty() || id != thread) {
        return Err(io::Error::other(
            "no exact recorded Codex conversation to preserve",
        ));
    }
    if row.get("kind").and_then(Value::as_str) != Some("codex") {
        return Err(io::Error::other(
            "account retargeting requires a native Codex session",
        ));
    }
    if thread.is_empty()
        || !thread
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'-')
    {
        return Err(io::Error::other(
            "no recorded Codex conversation to preserve; wait until its session id is available",
        ));
    }
    eprintln!("result=<redacted thread>");
    Ok(thread)
}

/// Refuse separate rollouts, including dangling links, before touching the destination.
/// Parameters: source_home - current account; target_home - selected account; thread - validated thread.
/// Returns: rollout paths when a hard link is needed or None for the same file.
fn require_rollout(
    source_home: &Path,
    target_home: &Path,
    thread: &str,
) -> io::Result<Option<(PathBuf, PathBuf)>> {
    eprintln!("source_home={source_home:?} target_home={target_home:?} thread=<redacted>");
    let session = Session::new("codex", thread, &source_home.to_string_lossy());
    let source = Resolver::default()
        .files(&session)
        .into_iter()
        .next()
        .ok_or_else(|| {
            io::Error::other(format!(
                "conversation {thread} is missing from the current Codex home"
            ))
        })?;
    let relative = source
        .strip_prefix(source_home.join("sessions"))
        .map_err(io::Error::other)?;
    let destination = target_home.join("sessions").join(relative);
    let result = match destination.symlink_metadata() {
        Ok(_) => {
            let original = source.metadata()?;
            if !destination
                .metadata()
                .is_ok_and(|other| other.dev() == original.dev() && other.ino() == original.ino())
            {
                return Err(io::Error::other(format!(
                    "destination already has a separate copy of conversation {thread}"
                )));
            }
            None
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => Some((source, destination)),
        Err(error) => return Err(error),
    };
    eprintln!("result=<redacted rollout paths>");
    Ok(result)
}

/// Apply a validated switch while the shared registry lock protects the original row.
/// Parameters: rows - locked session map; request - chosen login and startup requirements.
/// Returns: updated bookmark, null for a missing bookmark, or a preservation error.
fn apply(rows: &mut Row, request: &Request) -> io::Result<Value> {
    eprintln!("rows=<redacted> request=<redacted>");
    let Some(row) = rows
        .get_mut(strip(&request.id))
        .and_then(Value::as_object_mut)
        .filter(|row| !row.is_empty())
    else {
        eprintln!("null");
        return Ok(Value::Null);
    };
    let startup = request.expected.is_some();
    if startup && row.get("kind").and_then(Value::as_str) != Some("codex") {
        eprintln!("null");
        return Ok(Value::Null);
    }
    let mut env = row
        .get("launch_env")
        .and_then(Value::as_object)
        .cloned()
        .unwrap_or_default();
    let home = home_dir();
    let source = env
        .get("CODEX_HOME")
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .map_or_else(|| home.join(".codex"), |s| expand_home(s, &home));
    let target = Path::new(strip(&request.home));
    let changing = resolve(&source)? != resolve(target)?;
    if !startup || changing {
        let thread = require_thread(row, request.expected.as_deref())?;
        if let Some((rollout, destination)) = require_rollout(&source, target, thread)? {
            fs::create_dir_all(destination.parent().expect("within sessions directory"))?;
            fs::hard_link(rollout.canonicalize()?, destination)?;
        }
        if changing {
            goals::transfer(&source, target, thread).map_err(|error| {
                io::Error::other(format!("could not preserve native Codex goal: {error}"))
            })?;
            for field in &request.route_fields {
                row.remove(field);
            }
        }
    }
    env.insert("CODEX_HOME".into(), strip(&request.home).into());
    env.insert("ACC_CODEX_INSTANCE".into(), request.instance.clone().into());
    row.insert("launch_env".into(), env.into());
    eprintln!("result=<redacted bookmark>");
    Ok(Value::Object(row.clone()))
}

/// Commit the registry only when preservation of the chosen conversation succeeds.
/// Parameters: request - session ID, destination, routing keys and optional exact startup ID.
/// Returns: updated registry row, null for an absent selection, or the switch error.
pub(super) fn run(request: Request) -> io::Result<Value> {
    eprintln!("request=<redacted>");
    if strip(&request.id).is_empty() || strip(&request.home).is_empty() {
        eprintln!("null");
        return Ok(Value::Null);
    }
    let result = change(&request.root, |rows| {
        let result = apply(rows, &request);
        (matches!(result, Ok(Value::Object(_))), result)
    })??;
    eprintln!("result=<redacted bookmark>");
    Ok(result)
}

/// Check that a later switch has not taken ownership of the account fields.
/// Parameters: current - locked registry row; switched - row returned by the attempted switch.
/// Returns: true while this attempt still owns the login.
fn owns_login(current: &Row, switched: &Row) -> bool {
    eprintln!("current=<redacted> switched=<redacted>");
    let result = current.get("kind") == switched.get("kind")
        && current.get("created_at") == switched.get("created_at")
        && ["CODEX_HOME", "ACC_CODEX_INSTANCE"].iter().all(|key| {
            current.get("launch_env").and_then(|env| env.get(key))
                == switched.get("launch_env").and_then(|env| env.get(key))
        });
    eprintln!("{result}");
    result
}

/// Undo a failed pane reload without replacing concurrent observations or newer account routes.
/// Parameters: rows - locked session map; id - bookmark; original - previous session;
/// switched - attempted switch; route_fields - account-specific metadata cleared during a switch.
/// Returns: whether the registry changed, and a null response.
pub(super) fn rollback(
    rows: &mut Row,
    id: &str,
    original: &Row,
    switched: &Row,
    route_fields: &[String],
) -> (bool, Value) {
    eprintln!("rows=<redacted> id={id} original=<redacted> switched=<redacted> route_fields={route_fields:?}");
    let Some(row) = rows
        .get_mut(id)
        .and_then(Value::as_object_mut)
        .filter(|row| owns_login(row, switched))
    else {
        eprintln!("(false, null)");
        return (false, Value::Null);
    };
    let before = row.clone();
    if let Some(env) = row.get_mut("launch_env").and_then(Value::as_object_mut) {
        for key in ["CODEX_HOME", "ACC_CODEX_INSTANCE"] {
            if let Some(value) = original.get("launch_env").and_then(|env| env.get(key)) {
                env.insert(key.into(), value.clone());
            } else {
                env.remove(key);
            }
        }
        if env.is_empty() && !original.contains_key("launch_env") {
            row.remove("launch_env");
        }
    }
    if !route_fields.iter().any(|key| row.contains_key(key)) {
        for key in route_fields {
            if let Some(value) = original.get(key) {
                row.insert(key.clone(), value.clone());
            }
        }
    }
    let changed = *row != before;
    eprintln!("({changed}, null)");
    (changed, Value::Null)
}
