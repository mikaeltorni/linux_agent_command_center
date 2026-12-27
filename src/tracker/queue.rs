//! The queue of Local agents, and the agents that ended.

pub mod display;
pub mod launch;
use super::{alive, flag, now, pid, rows, scan, text, Object, Tracker};
use crate::clock;
use serde_json::Value;

/// Time for a queued agent to register before its item counts as finished.
const REGISTER_MICROS: i64 = 10_000_000;

/// Bring the agent table and the queue in line with the running processes.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: whether the table changed.
pub fn settle(tracker: &Tracker, state: &mut Object) -> bool {
    eprintln!("tracker=<redacted> state=<redacted>");
    let steps = [
        !remove_ended_agents(tracker, state).is_empty(),
        !scan::discover(tracker, state).is_empty(),
        deliver_interrupts(tracker, state),
        !cancel_orphans(tracker, state).is_empty(),
        finish_ended_items(tracker, state),
        mark_all_done(state),
    ];
    let changed = steps.contains(&true);
    eprintln!("result={changed}");
    changed
}

/// Count the queue items for display.
/// Parameters: state - agent table.
/// Returns: text such as `queued 1, running 0, done 2, failed 0, cancelled 0`.
pub fn counts(state: &Object) -> String {
    eprintln!("state=<tracker>");
    let items = state.get("qwen_queue").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default();
    let result = super::slots::display(items);
    eprintln!("{result}");
    result
}

/// Edit every item of the queue.
/// Parameters: state - agent table; edit - change that returns whether it altered the item.
/// Returns: the number of altered items.
fn edit_items(state: &mut Object, edit: impl FnMut(&mut Object) -> bool) -> usize {
    let items = state.get_mut("qwen_queue").and_then(Value::as_array_mut);
    items.into_iter().flatten().filter_map(Value::as_object_mut).map(edit).filter(|changed| *changed).count()
}

/// Remove agents whose process is gone.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: labels or tokens of the removed agents.
pub(crate) fn remove_ended_agents(tracker: &Tracker, state: &mut Object) -> Vec<String> {
    eprintln!("tracker=<redacted> state=<redacted>");
    let mut removed = Vec::new();
    if let Some(agents) = state.get_mut("agents").and_then(Value::as_object_mut) {
        agents.retain(|token, agent| {
            let Some(agent) = agent.as_object() else { return true };
            let lives = alive(pid(agent, "pid"));
            if !lives {
                removed.push(if flag(agent, "label") { text(agent, "label").to_string() } else { token.clone() });
            }
            lives
        });
    }
    if !removed.is_empty() {
        tracker.log.add(&format!("stale removed: {}", removed.join(", ")));
    }
    eprintln!("result={}", !removed.is_empty());
    removed
}

/// Clear any legacy pending Local interrupt entries without interrupting live sessions.
/// Parameters: _tracker - files and log; state - agent table.
/// Returns: whether any stale entries were cleared.
pub(crate) fn deliver_interrupts(_tracker: &Tracker, state: &mut Object) -> bool {
    eprintln!("_tracker=<redacted> state=<redacted>");
    let Some(pending) = state.get_mut("pending_qwen_interrupts").and_then(Value::as_object_mut) else {
        eprintln!("false");
        return false;
    };
    let cleared = clear_interrupts(pending);
    eprintln!("{cleared}");
    cleared
}

/// Discard obsolete Local interrupt records without signaling a process.
/// Parameters: pending - pending interrupt map or its key-only projection.
/// Returns: whether records were present.
pub(super) fn clear_interrupts(pending: &mut Object) -> bool {
    eprintln!("pending=<redacted>");
    let cleared = !pending.is_empty();
    pending.clear();
    eprintln!("{cleared}");
    cleared
}

/// Resolve an orphaned queue entry without modifying live or finished jobs.
/// Parameters: status - current queue state; owner - waiting process identifier.
/// Returns: replacement fields for an abandoned item, otherwise None.
pub(super) fn orphan_patch(status: &str, owner: i32) -> Option<Object> {
    eprintln!("status={status} owner={owner}");
    let result = match status {
        "queued" | "running" if owner > 0 && !alive(owner) => Some(Object::from_iter([
            ("status".into(), if status == "queued" { "cancelled" } else { "failed" }.into()),
            ("finished_at".into(), now().into()),
            ("stale_reason".into(), "owner process exited".into()),
        ])),
        _ => None,
    };
    eprintln!("result={result:?}");
    result
}

/// Close queue items whose waiting command is gone.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: identifiers of the items whose status changed.
pub(crate) fn cancel_orphans(tracker: &Tracker, state: &mut Object) -> Vec<String> {
    eprintln!("tracker=<redacted> state=<redacted>");
    let mut removed = Vec::new();
    edit_items(state, |item| {
        let Some(patch) = orphan_patch(text(item, "status"), pid(item, "owner_pid")) else {
            return false;
        };
        item.extend(patch);
        removed.push(item.get("id").and_then(Value::as_str).unwrap_or("unknown").to_string());
        true
    });
    if !removed.is_empty() {
        tracker.log.add(&format!("stale queue removed: {}", removed.join(", ")));
    }
    eprintln!("result={}", !removed.is_empty());
    removed
}

/// Check whether a registration can still arrive for an unowned job.
/// Parameters: id - job identifier; status - job state; started - registration timestamp;
/// owners - active job identifiers; time - current epoch microseconds.
/// Returns: elapsed microseconds for a job that should be completed.
pub(super) fn ended_age(id: &str, status: &str, started: &str, owners: &[String], time: i64) -> Option<i64> {
    eprintln!("id={id} status={status} started={started} owners=<queue> time={time}");
    let result = if status == "running" && !owners.iter().any(|owner| owner == id) {
        let age = clock::parse_iso(started).map_or(999_000_000, |start| time - start);
        (age >= REGISTER_MICROS).then_some(age)
    } else {
        None
    };
    eprintln!("result={result:?}");
    result
}

/// Identify work that keeps the Local queue busy.
/// Parameters: status - current queue state.
/// Returns: whether the job is queued or running.
pub(super) fn busy(status: &str) -> bool {
    eprintln!("status={status}");
    let result = matches!(status, "queued" | "running");
    eprintln!("{result}");
    result
}

/// Preserve a previously recorded idle transition until new work appears.
/// Parameters: working - queue has pending work; recorded - idle timestamp is present.
/// Returns: whether to set or clear the timestamp, or None to leave it untouched.
pub(super) fn idle_change(working: bool, recorded: bool) -> Option<bool> {
    eprintln!("working={working} recorded={recorded}");
    let result = (working || !recorded).then_some(!working);
    eprintln!("result={result:?}");
    result
}

/// Close running items whose agent ended.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: whether an item changed.
fn finish_ended_items(tracker: &Tracker, state: &mut Object) -> bool {
    eprintln!("tracker=<tracker> state=<private>");
    let active: Vec<String> = rows(state, "agents").map(|(_, agent)| text(agent, "queue_id").to_string()).filter(|id| !id.is_empty()).collect();
    let time = clock::now_micros();
    let changed = edit_items(state, |item| {
        let id = text(item, "id").to_string();
        let Some(age) = ended_age(&id, text(item, "status"), text(item, "started_at"), &active, time) else {
            return false;
        };
        item.insert("status".into(), "done".into());
        if !flag(item, "finished_at") {
            item.insert("finished_at".into(), now().into());
        }
        tracker.log.add(&format!("queue orphan done {id} age={:.0}s", age as f64 / 1e6));
        true
    });
    let result = changed > 0;
    eprintln!("{result}");
    result
}

/// Record when the queue became empty.
/// Parameters: state - agent table.
/// Returns: whether the record changed.
fn mark_all_done(state: &mut Object) -> bool {
    eprintln!("state=<tracker>");
    let items = state.get("qwen_queue").and_then(Value::as_array);
    let working = items.into_iter().flatten().any(|item| busy(item["status"].as_str().unwrap_or_default()));
    let Some(set_time) = idle_change(working, flag(state, "all_done_since")) else {
        eprintln!("false");
        return false;
    };
    let since = if set_time { now().into() } else { Value::Null };
    let unchanged = state.get("all_done_since") == Some(&since) && state.get("all_done_announced") == Some(&Value::Bool(false));
    state.insert("all_done_since".into(), since);
    state.insert("all_done_announced".into(), false.into());
    let result = !unchanged;
    eprintln!("{result}");
    result
}
