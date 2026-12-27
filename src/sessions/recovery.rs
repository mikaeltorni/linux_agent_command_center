//! Decide which conversation a bookmark may restore and whether another pane owns it.
use super::{edit, launch, restore, Row};
use crate::pytext::strip;
use crate::state::registry::{self, text};
use crate::worktree::git::resolve;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap};
use std::io;
use std::path::{Path, PathBuf};

#[derive(Deserialize)]
pub struct Scope {
    root: PathBuf,
    project: String,
    kind: String,
    id: String,
}

/// Resolve one registry generation, caching repeated project paths during this lookup.
/// Parameters: scope - requested provider, checkout and bookmark.
/// Returns: peer rows in this checkout, including the current bookmark.
fn peers(scope: &Scope) -> io::Result<Vec<Row>> {
    eprintln!("scope=<redacted>");
    let wanted = resolve(Path::new(&scope.project))?;
    let mut paths = HashMap::new();
    let mut result = Vec::new();
    for (_, value) in registry::sessions(&scope.root)? {
        let Value::Object(row) = value else { continue };
        if row.get("kind").and_then(Value::as_str).unwrap_or("") != scope.kind {
            continue;
        }
        let path = row
            .get("project_path")
            .and_then(Value::as_str)
            .unwrap_or("");
        let matches = paths
            .entry(path.to_owned())
            .or_insert_with(|| resolve(Path::new(path)).is_ok_and(|p| p == wanted));
        if *matches {
            result.push(row);
        }
    }
    eprintln!("result=<redacted rows>");
    Ok(result)
}

/// Find claims using the same OpenCode selector handling as atomic binding.
/// Parameters: scope - checkout and provider, excluding this bookmark.
/// Returns: unique conversation IDs or a registry read error.
pub(super) fn claims(scope: Scope) -> io::Result<Value> {
    eprintln!("scope=<redacted>");
    let ids: BTreeSet<_> = peers(&scope)?
        .iter()
        .filter(|row| row.get("id").and_then(Value::as_str).unwrap_or("") != strip(&scope.id))
        .map(edit::conversation)
        .filter(|id| !id.is_empty())
        .collect();
    eprintln!("result=<redacted conversations>");
    Ok(json!(ids))
}

/// Read the exact launch selector for Cline and Claude login arbitration.
/// Parameters: row - matching provider bookmark.
/// Returns: explicit conversation or an empty string.
fn explicit(row: &Row) -> String {
    eprintln!("row=<redacted>");
    let command = row
        .get("launch_command")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .map(str::to_owned)
        .collect();
    let selected = if text(row, "kind") == "cline" {
        restore::cline(command)[1]["--id"].clone()
    } else {
        restore::claude(command)[1].clone()
    };
    let result = selected.as_str().unwrap_or("").to_owned();
    eprintln!("result=<redacted conversation>");
    result
}

/// Select the most recent explicit bookmark before Python checks competing live panes.
/// Parameters: scope - current bookmark and checkout; runtime - validated conversation.
/// Returns: eligibility and competing tmux names, or a registry read error.
pub(super) fn ownership(scope: Scope, runtime: String) -> io::Result<Value> {
    eprintln!("scope=<redacted> runtime=<redacted>");
    let mut competitors = Vec::new();
    let mut owner = None;
    let rows = peers(&scope)?;
    for row in &rows {
        let selected = explicit(row);
        let id = text(row, "id");
        let conversation = if selected.is_empty() {
            row.get("runtime_session_id")
                .and_then(Value::as_str)
                .unwrap_or("")
        } else {
            &selected
        };
        if runtime != conversation {
            continue;
        }
        if id != scope.id {
            competitors.push(text(row, "tmux_name"));
        }
        if !selected.is_empty() {
            owner = owner.max(Some((text(row, "created_at"), id)));
        }
    }
    let eligible = owner.map_or(competitors.is_empty(), |(_, id)| id == scope.id);
    eprintln!("result=<redacted ownership>");
    Ok(json!([eligible, competitors]))
}

#[derive(Deserialize)]
pub struct Retry {
    live: bool,
    replace: bool,
    kind: String,
    chosen: String,
    stored: String,
}

/// Require a live Codex pane and matching thread before retrying an interrupted turn.
/// Parameters: request - live pane state and the requested and stored threads.
/// Returns: whether the queued turn can be safely retried.
pub(super) fn retry(request: Retry) -> Value {
    eprintln!("request=<redacted>");
    let allowed = request.live
        && request.replace
        && request.kind == "codex"
        && !request.chosen.is_empty()
        && request.chosen == request.stored;
    eprintln!("{allowed}");
    json!(allowed)
}

#[derive(Deserialize)]
pub struct Identity {
    kind: String,
    stored: String,
    chosen: String,
    hook: String,
    command: Vec<String>,
    prompt: String,
    automatic: bool,
    login: bool,
    provider: bool,
    validator: bool,
    resolver: bool,
    explicit: Option<String>,
    checked: Option<bool>,
    candidate: Option<String>,
    verified: Option<bool>,
}

/// Decide whether a provider lookup is safe and what to do with its result.
/// Parameters: request - saved launch, lookup capabilities and any completed checks.
/// Returns: next callback request, a binding decision, or an empty picker identity.
fn fallback(request: &Identity) -> Value {
    eprintln!("request=<redacted>");
    let matched = request.provider
        && !request.prompt.is_empty()
        && request
            .command
            .last()
            .is_some_and(|arg| arg.starts_with(&request.prompt));
    let result =
        if request.kind == "opencode" && (!request.stored.is_empty() || !request.hook.is_empty()) {
            json!([
                "reject",
                "session restore could not validate the native OpenCode session"
            ])
        } else if !request.resolver || (request.login && !matched) {
            json!(["use", "", false])
        } else if let Some(candidate) = &request.candidate {
            if candidate.is_empty() {
                json!(["use", "", false])
            } else if request.validator && request.verified.is_none() {
                json!(["verified", candidate])
            } else if request.verified.unwrap_or(!request.login) {
                json!([
                    "bind",
                    candidate,
                    false,
                    request.automatic,
                    false,
                    request.automatic
                ])
            } else {
                json!(["use", "", false])
            }
        } else {
            json!(["resolve"])
        };
    eprintln!("result=<redacted recovery decision>");
    result
}

/// Validate a launch selector or stored ID, allowing an assigned ID to survive stale metadata.
/// Parameters: request - saved launch and completed callback results; selected - explicit conversation.
/// Returns: validation request, final identity, binding instructions or recovery fallback.
fn select(request: &Identity, selected: &str) -> Value {
    eprintln!("request=<redacted> selected=<redacted>");
    let named = !selected.is_empty();
    let id = if named { selected } else { &request.stored };
    let checked = request.checked.unwrap_or(false);
    let valid = checked || (!request.validator && !request.login);
    let result = if id.is_empty() {
        fallback(request)
    } else if request.validator && request.checked.is_none() {
        json!(["checked", id])
    } else if named && !valid {
        json!([
            "reject",
            "session restore could not validate explicit session"
        ])
    } else if named && id != request.stored {
        json!([
            "bind",
            id,
            checked,
            matches!(request.kind.as_str(), "opencode" | "antigravity"),
            request.kind == "opencode",
            true
        ])
    } else if valid || launch::assigned(&request.command, &request.kind, &request.hook) == id {
        json!(["use", id, checked])
    } else {
        fallback(request)
    };
    eprintln!("result=<redacted recovery decision>");
    result
}

/// Prefer a manual override, then a launch selector, stored binding, and verified lookup.
/// Parameters: request - immutable launch facts and completed callbacks.
/// Returns: the next required action, with only the arguments needed by the adapter.
pub(super) fn identity(request: Identity) -> Value {
    eprintln!("request=<redacted>");
    let explicit = matches!(request.kind.as_str(), "cline" | "claude")
        || (request.stored.is_empty()
            && matches!(request.kind.as_str(), "antigravity" | "opencode"));
    let result = if !request.chosen.is_empty() {
        json!(["use", request.chosen, false])
    } else if explicit && request.explicit.is_none() {
        json!(["explicit"])
    } else {
        select(&request, request.explicit.as_deref().unwrap_or(""))
    };
    eprintln!("result=<redacted recovery decision>");
    result
}
