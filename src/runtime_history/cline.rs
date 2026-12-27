//! Project history and restore decisions for Cline.
use super::databases;
use crate::{
    pytext::{is_space, strip, truthy},
    worktree::git::resolve,
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

#[derive(Deserialize)]
#[serde(tag = "mode", rename_all = "snake_case")]
pub enum Request {
    Project {
        project: PathBuf,
        history: String,
        latest: bool,
    },
    Rows {
        entries: Vec<Value>,
    },
    Contains {
        history: String,
        id: String,
    },
    Local {
        project: PathBuf,
        home: PathBuf,
        settings: Value,
        id: String,
    },
    Position {
        number: Option<usize>,
        count: usize,
    },
}

/// Decode only a history list from the provider response.
/// Parameters: history - Cline stdout.
/// Returns: recorded sessions, empty for an invalid response.
fn parse(history: &str) -> Vec<Value> {
    eprintln!("history=<private>");
    let result = serde_json::from_str(history).unwrap_or_default();
    eprintln!("result=<history>");
    result
}

/// Preserve text identifiers and numeric values from older history entries.
/// Parameters: value - provider field.
/// Returns: field as text, empty for absent values.
fn text(value: &Value) -> String {
    eprintln!("value=<private>");
    let result = if !truthy(value) {
        String::new()
    } else if let Some(raw) = value.as_str() {
        raw.to_owned()
    } else {
        value.to_string()
    };
    eprintln!("result=<private>");
    result
}

/// Accept a session only when its preferred workspace belongs to the project.
/// Parameters: entry - history row; project - resolved working directory.
/// Returns: whether the entry has an identity and matching root.
fn belongs(entry: &Value, project: &Path) -> bool {
    eprintln!("entry=<session> project={project:?}");
    let root = if truthy(&entry["workspaceRoot"]) {
        &entry["workspaceRoot"]
    } else {
        &entry["cwd"]
    };
    let result = truthy(&entry["sessionId"])
        && resolve(Path::new(&text(root))).is_ok_and(|path| path == project);
    eprintln!("result={result}");
    result
}

/// Use provider order for automatic resume and descending update times for the menu.
/// Parameters: project - requested workspace; entries - decoded history; latest - return the first matching ID.
/// Returns: selected ID or sorted entries.
fn select(project: &Path, entries: Vec<Value>, latest: bool) -> Value {
    eprintln!("project={project:?} entries=<history> latest={latest}");
    let wanted = resolve(project).unwrap_or_else(|_| project.to_owned());
    let mut matching = entries.into_iter().filter(|row| belongs(row, &wanted));
    let result = if latest {
        json!(matching
            .next()
            .map(|row| text(&row["sessionId"]))
            .unwrap_or_default())
    } else {
        let mut rows: Vec<_> = matching.collect();
        rows.sort_by_cached_key(|row| std::cmp::Reverse(text(&row["updatedAt"])));
        Value::Array(rows)
    };
    eprintln!("result=<selection>");
    result
}

/// Remove the user input wrapper, normalize whitespace and limit the displayed label.
/// Parameters: entry - one history row.
/// Returns: menu key and visible label.
fn row(entry: &Value) -> Value {
    eprintln!("entry=<private>");
    let raw = strip(entry["prompt"].as_str().unwrap_or_default());
    let inner = raw
        .strip_prefix("<user_input")
        .and_then(|s| s.split_once('>'))
        .and_then(|(_, body)| body.rsplit_once("</user_input>"))
        .map_or(raw, |(body, _)| body);
    let label = inner
        .split(is_space)
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join(" ");
    let preview = if label.is_empty() {
        "(no prompt)".to_owned()
    } else {
        label.chars().take(70).collect()
    };
    let stamp = text(&entry["updatedAt"])
        .chars()
        .take(16)
        .collect::<String>()
        .replace('T', " ");
    let result = json!([text(&entry["sessionId"]), format!("{stamp}  {preview}")]);
    eprintln!("result=<private menu row>");
    result
}

/// Resolve one storage override against Cline's working directory.
/// Parameters: project - absolute project; settings - storage variables; key - selected variable; fallback - default location.
/// Returns: absolute storage path.
fn location(project: &Path, settings: &Value, key: &str, fallback: PathBuf) -> PathBuf {
    eprintln!("project={project:?} settings=<storage> key={key} fallback={fallback:?}");
    let result = settings[key]
        .as_str()
        .map(strip)
        .filter(|s| !s.is_empty())
        .map_or(fallback, |s| project.join(s));
    eprintln!("result={result:?}");
    result
}

/// Check local storage only when no external hub owns the conversation.
/// Parameters: project - absolute project; home - desktop home; settings - storage overrides and hub presence; id - native conversation.
/// Returns: whether a local database or manifest confirms the conversation.
fn local(project: &Path, home: &Path, settings: &Value, id: &str) -> bool {
    eprintln!("project={project:?} home={home:?} settings=<storage> id=<private>");
    let backend = strip(
        settings["CLINE_SESSION_BACKEND_MODE"]
            .as_str()
            .unwrap_or_default(),
    );
    let result = matches!(backend, "" | "auto" | "local") && !truthy(&settings["hub"]) && {
        let base = location(project, settings, "CLINE_DIR", home.join(".cline"));
        let data = location(project, settings, "CLINE_DATA_DIR", base.join("data"));
        let database =
            location(project, settings, "CLINE_DB_DATA_DIR", data.join("db")).join("sessions.db");
        let sessions = location(
            project,
            settings,
            "CLINE_SESSION_DATA_DIR",
            data.join("sessions"),
        );
        databases::cline_local_session_exists(id, &database, &sessions)
    };
    eprintln!("result={result}");
    result
}

/// Convert a validated one-based menu selection to an array index.
/// Parameters: number - parsed terminal choice; count - displayed row count.
/// Returns: selected index or null for a cancelled or invalid selection.
fn position(number: Option<usize>, count: usize) -> Value {
    eprintln!("number={number:?} count={count}");
    let result = json!(number.filter(|n| (1..=count).contains(n)).map(|n| n - 1));
    eprintln!("result={result}");
    result
}

/// Route the requested history operation.
/// Parameters: request - typed menu, history or restore input.
/// Returns: result for the Python terminal or process boundary.
pub fn answer(request: &Request) -> Value {
    eprintln!("request=<private>");
    let result = match request {
        Request::Project {
            project,
            history,
            latest,
        } => select(project, parse(history), *latest),
        Request::Rows { entries } => Value::Array(entries.iter().map(row).collect()),
        Request::Contains { history, id } => json!(parse(history)
            .iter()
            .any(|entry| text(&entry["sessionId"]) == *id)),
        Request::Local {
            project,
            home,
            settings,
            id,
        } => json!(local(project, home, settings, id)),
        Request::Position { number, count } => position(*number, *count),
    };
    eprintln!("result=<private>");
    result
}
