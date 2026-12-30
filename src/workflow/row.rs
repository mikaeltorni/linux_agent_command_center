//! Plan and turn state of a taskbar row.

use super::{checkpoint, display::AWAITING, plan_path, progress};
use crate::clock::{iso_micros, parse_iso};
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::PathBuf;

/// Start of the turn names that the Antigravity bridge gives to a resumed task.
const CONTINUATION_PREFIX: &str = "ag-resume-";

/// Published fields of one row. Times are ISO text.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Row {
    /// Plan of the session.
    source: Option<PathBuf>,
    /// Agent kind.
    kind: String,
    /// Current model and reasoning tier from this session's status row.
    model: String,
    reasoning_effort: String,
    /// Published phase.
    phase: String,
    /// Rule that chose the phase.
    phase_reason: String,
    /// Confirmed end of the last turn.
    ready_completed_at: String,
    /// Start of the shown clock.
    run_started_at: String,
}

/// Work out the fields that depend on the plan.
///
/// Parameters: row - current fields; observed - lifecycle time as ISO text;
///     now - nanoseconds since the epoch.
/// Returns: the plan and the fields it replaces. `awaiting_prompt` tells that no plan exists yet.
pub fn present(row: &Row, observed: &str, now: i64) -> Value {
    eprintln!("row=<private> observed={observed} now={now}");
    let mut progress = row.source.as_deref().map(|path| progress::read_at(path, now)).unwrap_or_default();
    progress.observe_parent(&row.kind, &row.model, &row.reasoning_effort);
    let workflow = progress.payload();
    let request = row.source.as_deref().and_then(|path| checkpoint::read_request(&plan_path(path))).unwrap_or_default();
    let is = |key: &str, value: bool| workflow.get(key).and_then(Value::as_bool) == Some(value);
    let label = workflow["label"].as_str().unwrap_or_default();
    let ended = workflow["interaction"]["state"] == "complete";
    let done = row.phase == "DONE";
    let projected = row.phase == "RUNNING" && row.phase_reason == "workflow-turn";
    // An idle observation can lack a confirmed end, for example after a
    // terminal was restored. Its time still replaces older requests.
    let done_at = parse_iso(&row.ready_completed_at).or_else(|| parse_iso(observed));
    let restarted = done && !ended && done_at.is_some_and(|at| request.requested_at > nanoseconds(at));
    let open = workflow["interaction"]["mode"] == "question" || is("available", true) && is("task_complete", false);
    let skipped = workflow.get("skipped_text").is_some() && matches!(label, "Complete" | "Interrupted");
    let hidden = done && !restarted && !row.ready_completed_at.is_empty() && !open && !skipped;
    let shown = |time: &str| if restarted { String::new() } else { time.to_owned() };
    let mut fields = json!({
        "phase": if restarted { "RUNNING" } else { &row.phase },
        "ready_completed_at": shown(&row.ready_completed_at),
        "run_started_at": shown(&row.run_started_at),
    });
    // Only a provisional clock belongs to the plan. A start that the tracker
    // recorded stays valid through steering and plan rewrites.
    if projected && ended {
        fields["phase"] = "DONE".into();
        fields["phase_reason"] = "workflow-end".into();
        fields["run_active"] = false.into();
        fields["run_started_at"] = "".into();
    } else if restarted || projected {
        fields["phase_reason"] = "workflow-turn".into();
        let turn = request.turn_id.as_deref().unwrap_or_default();
        if is("available", true) && !turn.is_empty() && !request.steering && !is("task_complete", true) && !ended {
            let resumed = row.kind == "antigravity" && turn.starts_with(CONTINUATION_PREFIX);
            let origin = if resumed && request.plan_requested_at > 0 { request.plan_requested_at } else { request.requested_at };
            fields["run_active"] = true.into();
            fields["run_started_at"] = iso_micros(microseconds(origin)).into();
        }
    }
    let awaiting = is("available", false) && label == AWAITING;
    fields["workflow"] = if hidden { Value::Null } else { workflow };
    let result = json!({"fields": fields, "awaiting_prompt": awaiting});
    eprintln!("result=<workflow presentation>");
    result
}

/// Convert a time the way Python's `int(moment.timestamp() * 1e9)` does.
///
/// Parameters: micros - microseconds since the epoch.
/// Returns: nanoseconds since the epoch.
fn nanoseconds(micros: i64) -> i64 {
    (micros as f64 / 1e6 * 1e9) as i64
}

/// Convert a time the way Python's `datetime.fromtimestamp(nanos / 1e9)` does.
///
/// Parameters: nanos - nanoseconds since the epoch.
/// Returns: microseconds since the epoch.
fn microseconds(nanos: i64) -> i64 {
    let seconds = nanos as f64 / 1e9;
    seconds.trunc() as i64 * 1_000_000 + (seconds.fract() * 1e6).round_ties_even() as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Present a row whose request was sent at second 200.
    ///
    /// Parameters: name - unique test name; row - row without its plan; request - extra request fields.
    /// Returns: the replaced fields.
    fn fields(name: &str, mut row: Value, request: &str) -> Value {
        let folder = std::env::temp_dir().join(format!("acc-row-{name}-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let plan = folder.join("plan.md");
        std::fs::write(&plan, "## Tasks\n\n| Order | Task | Status | Details |\n|---|---|---|---|\n| 1 | Investigate | in_progress | - |\n").unwrap();
        std::fs::write(plan.with_extension("request.json"), format!("{{\"requested_at_ns\": 200000000000{request}}}")).unwrap();
        row["source"] = json!(plan);
        let result = present(&serde_json::from_value(row).unwrap(), "1970-01-01T00:01:40+00:00", 300_000_000_000);
        std::fs::remove_dir_all(folder).unwrap();
        result["fields"].clone()
    }

    /// A prompt after the last end shows the row as running again.
    #[test]
    fn restarts_a_finished_row() {
        let shown = fields("restart", json!({"phase": "DONE"}), ", \"turn_id\": \"t\"");
        assert_eq!(shown["phase"], "RUNNING");
        assert_eq!(shown["phase_reason"], "workflow-turn");
        assert_eq!(shown["run_started_at"], "1970-01-01T00:03:20+00:00");
        let later = json!({"phase": "DONE", "ready_completed_at": "1970-01-01T00:04:00+00:00"});
        assert_eq!(fields("finished", later, "")["phase"], "DONE");
    }

    /// Only a clock that came from the plan is replaced.
    #[test]
    fn keeps_a_recorded_clock() {
        let row = json!({"phase": "RUNNING", "phase_reason": "in-flight-footer", "run_started_at": "x"});
        let shown = fields("clock", row, ", \"turn_id\": \"t\"");
        assert_eq!((&shown["run_started_at"], shown.get("run_active")), (&json!("x"), None));
    }

    /// A resumed Antigravity task keeps the time of its first prompt.
    #[test]
    fn keeps_the_first_prompt_of_a_resumed_task() {
        let row = json!({"kind": "antigravity", "phase": "RUNNING", "phase_reason": "workflow-turn"});
        let shown = fields("resume", row, ", \"plan_requested_at_ns\": 100000000000, \"turn_id\": \"ag-resume-1\"");
        assert_eq!(shown["run_started_at"], "1970-01-01T00:01:40+00:00");
    }
}
