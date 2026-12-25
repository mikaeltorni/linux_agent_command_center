use super::*;
use serde_json::{json, Value};

/// Name the time some seconds after the start of the test day.
///
/// Parameters: seconds - offset.
/// Returns: ISO text.
fn at(seconds: i64) -> String {
    iso_micros(parse_iso("2026-07-23T12:00:00+00:00").unwrap() + seconds * SECOND)
}

/// Create an empty folder for one test.
///
/// Parameters: name - unique test name.
/// Returns: path of a history file in it.
fn file(name: &str) -> PathBuf {
    let folder = std::env::temp_dir().join(format!("acc-run-record-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&folder);
    std::fs::create_dir_all(&folder).unwrap();
    folder.join("agent_work_history.json")
}

/// Run one pass over one terminal.
///
/// Parameters: path - history file, if any; now - offset of the pass; terminal - terminal fields.
/// Returns: the reply for the terminal.
fn pass(path: Option<&PathBuf>, now: i64, mut terminal: Value) -> Value {
    terminal["name"] = json!("acc-x");
    let query = serde_json::from_value(json!({"history": path, "now": at(now), "terminals": [terminal]})).unwrap();
    serde_json::to_value(read(&query, &mut Vec::new()).unwrap()).unwrap()[0].take()
}

/// Read the saved row of the test terminal.
///
/// Parameters: path - history file.
/// Returns: the row, or null.
fn saved(path: &PathBuf) -> Value {
    let text = std::fs::read(path).unwrap_or_else(|_| b"{}".to_vec());
    serde_json::from_slice::<Value>(&text).unwrap()["sessions"]["acc-x"].take()
}

/// A run's start and end are written at once; a continuing run waits a minute.
#[test]
fn writes_starts_and_ends_at_once() {
    let path = file("writes");
    let running = json!({"kind": "claude", "phase": "RUNNING"});
    let row = |since: &str, last: &str| json!({"last_worked_at": last, "working_since": since});
    pass(Some(&path), 0, running.clone());
    assert_eq!(saved(&path), row(&at(0), &at(0)));
    pass(Some(&path), 6, running.clone());
    assert_eq!(saved(&path), row(&at(0), &at(0)));
    pass(Some(&path), 60, running);
    assert_eq!(saved(&path), row(&at(0), &at(60)));
    let idle = pass(Some(&path), 70, json!({"kind": "claude", "phase": "DONE", "ended": at(65)}));
    assert_eq!(saved(&path), row("", &at(65)));
    assert_eq!(idle["last_worked_at"], json!(at(65)));
}

/// An idle terminal never writes, and a new turn restarts the streak.
#[test]
fn follows_turns_and_ignores_idle_terminals() {
    let path = file("turns");
    pass(Some(&path), 0, json!({"kind": "claude", "phase": "DONE"}));
    assert!(!path.exists());
    for (now, start) in [(10, 5), (20, 5), (30, 25)] {
        pass(Some(&path), now, json!({"kind": "claude", "phase": "RUNNING", "active": true, "started": at(start)}));
        assert_eq!(saved(&path)["working_since"], json!(at(start)));
    }
}

/// Files that are damaged, foreign or old load without an error.
#[test]
fn reads_files_of_other_processes() {
    let path = file("foreign");
    std::fs::write(&path, "{broken").unwrap();
    assert_eq!(pass(Some(&path), 0, json!({"phase": "DONE"}))["last_worked_at"], Value::Null);
    let old = at(-31 * 86_400);
    let rows = json!({"acc-x": {"last_worked_at": "2026-07-21T12:00:00Z", "working_since": "soon"}, "old": {"last_worked_at": old}, "bad": 3});
    std::fs::write(&path, json!({"sessions": rows}).to_string()).unwrap();
    assert_eq!(pass(Some(&path), 0, json!({"phase": "DONE"}))["last_worked_at"], json!(at(-2 * 86_400)));
    pass(Some(&path), 1, json!({"kind": "claude", "phase": "RUNNING"}));
    let text = std::fs::read_to_string(&path).unwrap();
    assert!(text.contains("acc-x") && !text.contains("old"));
}

/// Codex needs a hook or a moving counter; a waiting or finished screen is not work.
#[test]
fn proves_codex_runs() {
    let path = file("codex");
    let mut terminal = json!({"kind": "codex", "agent_kind": "codex", "phase": "RUNNING", "reason": "in-flight-footer", "footer_elapsed": 40});
    let first = pass(Some(&path), 0, terminal.clone());
    assert_eq!(first["last_worked_at"], Value::Null);
    assert_eq!(first["run_started_at"], json!(at(0)));
    terminal["previous_footer_elapsed"] = json!(40);
    terminal["footer_elapsed"] = json!(46);
    terminal["footer_advancing"] = json!(true);
    terminal["footer_progress"] = json!(at(6));
    terminal["memo"] = first["memo"].clone();
    let proven = pass(Some(&path), 6, terminal.clone());
    assert_eq!(proven["run_started_at"], json!(at(-40)));
    assert_eq!(proven["memo"]["ready_run_seen"], json!(true));
    terminal["limited"] = json!(true);
    pass(Some(&path), 8, terminal);
    assert_eq!(saved(&path)["working_since"], json!(""));
}

/// A finish counts only after a proven run, or with an end hook of the same turn.
#[test]
fn cues_only_proven_finishes() {
    let finish = |memo: Value| json!({"kind": "claude", "phase": "DONE", "completed_footer": "Worked 2m", "new_footer": true, "memo": memo});
    assert_eq!(pass(None, 9, finish(json!({})))["ready_completed_at"], Value::Null);
    let live = pass(None, 5, json!({"kind": "claude", "phase": "RUNNING", "reason": "in-flight-footer"}));
    let done = pass(None, 9, finish(live["memo"].clone()));
    assert_eq!(done["ready_completed_at"], json!(at(9)));
    assert_eq!(done["memo"]["ready_footer_last"], json!("Worked 2m"));
    let hook = json!({"kind": "codex", "phase": "DONE", "started": at(1), "ended": at(4)});
    assert_eq!(pass(None, 9, hook)["ready_completed_at"], json!(at(4)));
    let stale = json!({"kind": "codex", "phase": "DONE", "started": at(5), "ended": at(4)});
    assert_eq!(pass(None, 9, stale)["ready_completed_at"], Value::Null);
}

/// The clock stops during a question and then continues without the pause.
#[test]
fn pauses_the_clock() {
    let turn = |phase: &str, memo: &Value| json!({"kind": "claude", "phase": phase, "active": true, "started": at(0), "memo": memo});
    let work = pass(None, 10, turn("RUNNING", &json!({})));
    let wait = pass(None, 30, turn("ATTN", &work["memo"]));
    assert_eq!((&wait["run_started_at"], &wait["paused_elapsed"]), (&Value::Null, &json!(30)));
    let wait = pass(None, 50, turn("ATTN", &wait["memo"]));
    assert_eq!(wait["paused_elapsed"], json!(30));
    let work = pass(None, 60, turn("RUNNING", &wait["memo"]));
    assert_eq!((&work["run_started_at"], &work["task_started_at"]), (&json!(at(30)), &json!(at(0))));
    let mut next = turn("RUNNING", &work["memo"]);
    next["started"] = json!(at(70));
    assert_eq!(pass(None, 71, next)["run_started_at"], json!(at(70)));
}

/// A busy model stops the clock, and an empty capture keeps the last answer until the turn ends.
#[test]
fn keeps_capacity_through_empty_captures() {
    let busy = pass(None, 5, json!({"phase": "STOPPED", "capacity": true, "started": at(0)}));
    assert_eq!(busy["memo"]["model_at_capacity"], json!(true));
    let mut blank = json!({"phase": "STOPPED", "started": at(0), "memo": busy["memo"]});
    assert_eq!(pass(None, 6, blank.clone())["memo"]["model_at_capacity"], json!(true));
    blank["hook_ended"] = json!(true);
    assert_eq!(pass(None, 6, blank)["memo"]["model_at_capacity"], json!(false));
}

/// The history never times a Codex run without a moving counter, and other agents use it.
#[test]
fn uses_the_observed_start_only_where_it_is_proof() {
    let path = file("observed");
    let row = json!({"sessions": {"acc-x": {"working_since": at(-90), "last_worked_at": at(-5)}}});
    std::fs::write(&path, row.to_string()).unwrap();
    let open = json!({"kind": "codex", "agent_kind": "codex", "phase": "RUNNING", "active": true, "started": "soon"});
    assert_eq!(pass(Some(&path), 0, open)["run_started_at"], json!(at(0)));
    std::fs::write(&path, row.to_string()).unwrap();
    let claude = pass(Some(&path), 0, json!({"kind": "claude", "agent_kind": "claude", "phase": "RUNNING"}));
    assert_eq!(claude["run_started_at"], json!(at(-90)));
}

/// A clock state of another shape starts a new clock instead of failing the pass.
#[test]
fn replaces_a_damaged_clock() {
    let clock = json!({"display_start": 7, "offset": "x", "native_started_at": null});
    let run = pass(None, 9, json!({"kind": "claude", "phase": "RUNNING", "active": true, "started": at(2), "memo": {"run_clock": clock}}));
    assert_eq!(run["run_started_at"], json!(at(2)));
    assert!(read(&serde_json::from_value(json!({"now": "soon", "terminals": []})).unwrap(), &mut Vec::new()).is_err());
}
