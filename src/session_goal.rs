//! The goal that a Codex or Grok session is working on, for its taskbar row.

use rusqlite::{Connection, OpenFlags, OptionalExtension, types::ValueRef};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::path::Path;
use std::time::Duration;

/// Longest wait for a database that Codex is writing.
const BUSY_WAIT: Duration = Duration::from_millis(100);

/// One session whose goal is wanted.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Query {
    /// Data folder that can hold the goal database of Codex, or empty text.
    codex_home: String,
    /// Data folder of Grok, or empty text for another program.
    grok_home: String,
    /// Session ID of the CLI.
    thread: String,
    /// The goal state to report when the session's own files do not tell.
    active: bool,
}

/// What is known about a goal.
#[derive(Debug, Default, PartialEq, Serialize)]
pub struct Goal {
    /// The session's own files told the state.
    known: bool,
    /// The agent is working on the goal.
    active: bool,
    /// The user's description of an active goal.
    objective: String,
}

/// Read the goal of one session.
///
/// Parameters: query - session to read.
/// Returns: its goal.
pub fn read(query: &Query) -> Goal {
    let unknown = Goal { active: query.active, ..Goal::default() };
    if query.thread.is_empty() {
        return unknown;
    }
    let codex = if query.codex_home.is_empty() { None } else { codex(Path::new(&query.codex_home), &query.thread) };
    match codex {
        Some(goal) if query.grok_home.is_empty() || !goal.objective.is_empty() => goal,
        codex => grok(Path::new(&query.grok_home), &query.thread).or(codex).unwrap_or(unknown),
    }
}

/// Read a goal from the database of Codex.
///
/// Parameters: home - data folder; thread - session ID.
/// Returns: the goal, or None without a readable database.
fn codex(home: &Path, thread: &str) -> Option<Goal> {
    let database = home.join("goals_1.sqlite");
    if !database.is_file() {
        return None;
    }
    let text = |value: ValueRef| value.as_str().unwrap_or_default().to_owned();
    let flags = OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let connection = Connection::open_with_flags(database, flags).ok()?;
    connection.busy_timeout(BUSY_WAIT).ok()?;
    let row = connection
        .query_row("SELECT status, objective FROM thread_goals WHERE thread_id = ?", [thread], |row| {
            Ok((text(row.get_ref(0)?), text(row.get_ref(1)?)))
        })
        .optional()
        .ok()?;
    let (status, objective) = row.unwrap_or_default();
    Some(goal(&status, objective))
}

/// Read a goal from the state file of Grok.
///
/// Parameters: home - data folder, or an empty path; thread - session ID.
/// Returns: the goal, or None without a state file that tells it.
fn grok(home: &Path, thread: &str) -> Option<Goal> {
    // A folder in the ID would read another session's goal.
    if home.as_os_str().is_empty() || thread.contains('/') || thread == "." || thread == ".." {
        return None;
    }
    let file = std::fs::read_dir(home.join("sessions"))
        .ok()?
        .flatten()
        .map(|project| project.path().join(thread).join("goal/state.json"))
        .find(|file| file.is_file())?;
    let state: Value = serde_json::from_slice(&std::fs::read(file).ok()?).ok()?;
    let field = |name: &str| state[name].as_str().filter(|text| !text.is_empty());
    Some(goal(field("status")?, field("objective").or(field("goal")).unwrap_or_default().to_owned()))
}

/// Build a goal that a session's own files describe.
///
/// Parameters: status - saved state; objective - saved description.
/// Returns: the goal. One that is not active has no description.
fn goal(status: &str, objective: String) -> Goal {
    let active = status == "active";
    Goal { known: true, active, objective: if active { objective } else { String::new() } }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Create an empty data folder.
    ///
    /// Parameters: name - unique name of the test.
    /// Returns: its path.
    fn folder(name: &str) -> String {
        let folder = std::env::temp_dir().join(format!("acc-goal-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        folder.to_string_lossy().into_owned()
    }

    /// Name a goal.
    ///
    /// Parameters: known, active, objective - its fields.
    /// Returns: the expected goal.
    fn expected(known: bool, active: bool, objective: &str) -> Goal {
        Goal { known, active, objective: objective.into() }
    }

    /// The database decides once it exists. Without it the caller's state stays.
    #[test]
    fn reads_codex_goals() {
        let codex_home = folder("codex");
        let query = |thread: &str| Query { codex_home: codex_home.clone(), thread: thread.into(), active: true, ..Query::default() };
        assert_eq!(read(&query("a")), expected(false, true, ""));
        let database = Connection::open(Path::new(&codex_home).join("goals_1.sqlite")).unwrap();
        database.execute_batch("CREATE TABLE thread_goals (thread_id, status, objective);
            INSERT INTO thread_goals VALUES ('a', 'active', 'Ship it'), ('b', 'complete', 'Old')").unwrap();
        assert_eq!(read(&query("a")), expected(true, true, "Ship it"));
        assert_eq!(read(&query("b")), expected(true, false, ""));
        assert_eq!(read(&query("missing")), expected(true, false, ""));
        assert_eq!(read(&query("")), expected(false, true, ""));
    }

    /// Grok keeps each goal in a file, and a damaged file tells nothing.
    #[test]
    fn reads_grok_goals() {
        let grok_home = folder("grok");
        let goal = Path::new(&grok_home).join("sessions/project/a/goal");
        std::fs::create_dir_all(&goal).unwrap();
        let query = |thread: &str| Query { grok_home: grok_home.clone(), thread: thread.into(), ..Query::default() };
        for (state, result) in [
            (r#"{"status": "active", "goal": "Repair"}"#, expected(true, true, "Repair")),
            (r#"{"status": "paused", "objective": "Repair"}"#, expected(true, false, "")),
            ("{", expected(false, false, "")),
        ] {
            std::fs::write(goal.join("state.json"), state).unwrap();
            assert_eq!(read(&query("a")), result, "{state}");
        }
        assert_eq!(read(&query("../project/a")), expected(false, false, ""));
    }
}
