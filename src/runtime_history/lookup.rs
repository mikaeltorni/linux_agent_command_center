//! Route provider history hooks from the non-sensitive parts of launch metadata.
use crate::worktree::git::resolve;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashMap};
use std::path::PathBuf;

#[derive(Deserialize)]
pub struct Lookup {
    kind: String,
    registered: bool,
    provider: bool,
    default_home: String,
    current: HashMap<String, String>,
    saved: HashMap<String, String>,
    previous: String,
    claimed: BTreeSet<String>,
}

/// Choose provider, storage location and launch exclusions.
/// Parameters: request - provider, explicitly projected storage settings and claimed IDs.
/// Returns: handler name, storage argument and exclusions.
pub fn route(request: &Lookup) -> Value {
    eprintln!("request=<launch projection>");
    let current = &request.current;
    let saved = &request.saved;
    let setting =
        |env: &HashMap<String, String>, key: &str| env.get(key).filter(|s| !s.is_empty()).cloned();
    let home = setting(current, "CODEX_HOME").unwrap_or_else(|| request.default_home.clone());
    let mut blocked = request.claimed.clone();
    if !request.previous.trim().is_empty() {
        blocked.insert(request.previous.trim().to_owned());
    }
    let (handler, storage) = match request.kind.as_str() {
        "grok" => (
            "grok",
            setting(saved, "GROK_HOME")
                .or_else(|| setting(current, "GROK_HOME"))
                .or_else(|| setting(saved, "CODEX_HOME"))
                .unwrap_or(home),
        ),
        "opencode" => (
            "opencode",
            setting(
                if request.registered { saved } else { current },
                "XDG_DATA_HOME",
            )
            .unwrap_or_default(),
        ),
        "cline" | "claude" => (request.kind.as_str(), String::new()),

        _ if request.kind == "codex" || request.provider => (
            if request.registered {
                "launch"
            } else {
                "latest"
            },
            home,
        ),
        _ => ("", String::new()),
    };
    let result = json!([handler, storage, blocked]);
    eprintln!("result=<history route>");
    result
}

#[derive(Deserialize)]
pub struct Validation {
    kind: String,
    id: String,
    previous: String,
    explicit: String,
    stored: String,
    provider: bool,
}

/// Check identity exclusions before asking a provider for disk evidence.
/// Parameters: request - candidate, provider and saved launch identifiers.
/// Returns: verification mode and normalized identifier.
pub fn validate(request: &Validation) -> Value {
    eprintln!("request=<validation>");
    let id = request.id.trim();
    let explicit = id == request.explicit;
    let handler = match request.kind.as_str() {
        _ if id.is_empty() => "",
        "antigravity" | "opencode" => request.kind.as_str(),
        _ if !explicit && id == request.previous.trim() => "",
        "vibe" if id == request.stored.trim() => "stored",
        "claude" if explicit => "explicit",
        "claude" | "grok" | "cline" => request.kind.as_str(),
        "codex" => "rollout",
        _ if request.provider => "rollout",
        _ => "",
    };
    let result = json!([handler, id]);
    eprintln!("result=<validation mode>");
    result
}

/// Match aliases of the project directory in newest-first Claude history.
/// Parameters: project - requested directory; rows - pairs of directories and conversation IDs.
/// Returns: the first matching ID or empty text.
pub fn claude(project: &PathBuf, rows: &[(PathBuf, String)]) -> Value {
    eprintln!("project={project:?} rows=<history>");
    let wanted = resolve(project).unwrap_or_else(|_| project.clone());
    let result = rows
        .iter()
        .find(|(cwd, _)| resolve(cwd).map_or(cwd == project, |path| path == wanted))
        .map_or("", |(_, id)| id.as_str());
    eprintln!("result=<session>");
    json!(result)
}

/// Resolve local Cline paths only when the launch permits local history.
/// Parameters: cwd - absolute project path; home - account directory; settings - projected Cline storage keys.
/// Returns: database and session paths or null for remote history.
pub fn cline(
    cwd: &std::path::Path,
    home: &std::path::Path,
    settings: &HashMap<String, String>,
) -> Value {
    eprintln!("cwd={cwd:?} home={home:?} settings=<storage>");
    let get = |key: &str| settings.get(key).map_or("", |v| v.trim());
    let path = |key: &str, fallback: PathBuf| {
        if get(key).is_empty() {
            fallback
        } else {
            cwd.join(get(key))
        }
    };
    let result = if matches!(get("CLINE_SESSION_BACKEND_MODE"), "" | "auto" | "local")
        && get("CLINE_HUB_ADDRESS").is_empty()
    {
        let base = path("CLINE_DIR", home.join(".cline"));
        let data = path("CLINE_DATA_DIR", base.join("data"));
        let db = path("CLINE_DB_DATA_DIR", data.join("db")).join("sessions.db");
        let sessions = path("CLINE_SESSION_DATA_DIR", data.join("sessions"));
        json!([db, sessions])
    } else {
        Value::Null
    };
    eprintln!("result=<storage paths>");
    result
}
