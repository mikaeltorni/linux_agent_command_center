//! The queue of Local agents, and the agents that ended.

use super::{alive, flag, now, pid, rows, scan, text, Object, Tracker};
use crate::clock;
use serde_json::Value;

/// Time for a queued agent to register before its item counts as finished.
const REGISTER_MICROS: i64 = 10_000_000;

/// Bring the agent table and the queue in line with the running processes.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: whether the table changed.
pub fn settle(tracker: &Tracker, state: &mut Object) -> bool {
    let steps = [
        remove_ended_agents(tracker, state),
        scan::discover(tracker, state),
        deliver_interrupts(tracker, state),
        cancel_orphans(tracker, state),
        finish_ended_items(tracker, state),
        mark_all_done(state),
    ];
    steps.contains(&true)
}

/// Count the queue items for display.
/// Parameters: state - agent table.
/// Returns: text such as `queued 1, running 0, done 2, failed 0, cancelled 0`.
pub fn counts(state: &Object) -> String {
    let items: Vec<&Value> = state.get("qwen_queue").and_then(Value::as_array).into_iter().flatten().collect();
    let count = |status: &&str| format!("{status} {}", items.iter().filter(|item| item["status"] == **status).count());
    ["queued", "running", "done", "failed", "cancelled"].iter().map(count).collect::<Vec<_>>().join(", ")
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
/// Returns: whether an agent was removed.
fn remove_ended_agents(tracker: &Tracker, state: &mut Object) -> bool {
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
    !removed.is_empty()
}

/// Interrupt the Local agents whose turn ended while they were busy.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: whether an interrupt was due.
fn deliver_interrupts(tracker: &Tracker, state: &mut Object) -> bool {
    let Some(pending) = state.get_mut("pending_qwen_interrupts").and_then(Value::as_object_mut) else { return false };
    let pending = std::mem::take(pending);
    for (token, item) in &pending {
        if let Some((_, agent)) = rows(state, "agents").find(|(id, _)| *id == token).filter(|(_, agent)| alive(pid(agent, "pid"))) {
            interrupt(tracker, agent, item["reason"].as_str().unwrap_or("pending-turn-complete"));
        }
    }
    !pending.is_empty()
}

/// Send Ctrl+C to a queued Local agent, or to its wrapper when the agent cannot take it.
/// Parameters: tracker - files and log; agent - agent row; reason - text for the log.
/// Returns: None.
fn interrupt(tracker: &Tracker, agent: &Object, reason: &str) {
    if text(agent, "kind") != "qwen" || !(flag(agent, "queue_id") || flag(agent, "followup_chain")) {
        return;
    }
    let (child, wrapper) = (pid(agent, "child_pid"), pid(agent, "pid"));
    // SAFETY: these calls only take process identifiers. A negative target is a process group.
    let send = |target: i32| if unsafe { libc::kill(target, libc::SIGINT) } == 0 { Ok(()) } else { Err(std::io::Error::last_os_error()) };
    let (group, own) = unsafe { (libc::getpgid(wrapper), libc::getpgrp()) };
    let targets = [
        (alive(child), child, format!("child pid={child} wrapper_pid={wrapper}")),
        // Group 1 is excluded because -1 would reach every process of the user.
        (alive(wrapper) && group > 1 && group != own, -group, format!("wrapper pgid={group} pid={wrapper}")),
        (alive(wrapper), wrapper, format!("wrapper pid={wrapper}")),
    ];
    for (_, target, name) in targets.into_iter().filter(|(usable, ..)| *usable) {
        match send(target) {
            Ok(()) => return tracker.log.add(&format!("interrupt qwen {name} reason={reason}")),
            Err(error) => tracker.log.add(&format!("interrupt qwen {name} failed: {error}")),
        }
    }
}

/// Close queue items whose waiting command is gone.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: whether an item changed.
fn cancel_orphans(tracker: &Tracker, state: &mut Object) -> bool {
    let mut removed = Vec::new();
    edit_items(state, |item| {
        let status = match text(item, "status") {
            "queued" => "cancelled",
            "running" => "failed",
            _ => return false,
        };
        let owner = pid(item, "owner_pid");
        if owner <= 0 || alive(owner) {
            return false;
        }
        item.insert("status".into(), status.into());
        item.insert("finished_at".into(), now().into());
        item.insert("stale_reason".into(), "owner process exited".into());
        removed.push(item.get("id").and_then(Value::as_str).unwrap_or("unknown").to_string());
        true
    });
    if !removed.is_empty() {
        tracker.log.add(&format!("stale queue removed: {}", removed.join(", ")));
    }
    !removed.is_empty()
}

/// Close running items whose agent ended.
/// Parameters: tracker - files and log; state - agent table.
/// Returns: whether an item changed.
fn finish_ended_items(tracker: &Tracker, state: &mut Object) -> bool {
    let active: Vec<String> = rows(state, "agents").map(|(_, agent)| text(agent, "queue_id").to_string()).filter(|id| !id.is_empty()).collect();
    let time = clock::now_micros();
    let changed = edit_items(state, |item| {
        let id = text(item, "id").to_string();
        let age = clock::parse_iso(text(item, "started_at")).map_or(999_000_000, |started| time - started);
        if text(item, "status") != "running" || active.contains(&id) || age < REGISTER_MICROS {
            return false;
        }
        item.insert("status".into(), "done".into());
        if !flag(item, "finished_at") {
            item.insert("finished_at".into(), now().into());
        }
        tracker.log.add(&format!("queue orphan done {id} age={:.0}s", age as f64 / 1e6));
        true
    });
    changed > 0
}

/// Record when the queue became empty.
/// Parameters: state - agent table.
/// Returns: whether the record changed.
fn mark_all_done(state: &mut Object) -> bool {
    let items = state.get("qwen_queue").and_then(Value::as_array);
    let busy = items.into_iter().flatten().any(|item| matches!(item["status"].as_str(), Some("queued" | "running")));
    let since = if busy {
        Value::Null
    } else if flag(state, "all_done_since") {
        return false;
    } else {
        now().into()
    };
    let unchanged = state.get("all_done_since") == Some(&since) && state.get("all_done_announced") == Some(&Value::Bool(false));
    state.insert("all_done_since".into(), since);
    state.insert("all_done_announced".into(), false.into());
    !unchanged
}
