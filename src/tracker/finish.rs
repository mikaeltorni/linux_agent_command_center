//! Notice when the last running agent finishes, and announce it once.

pub mod publisher;

use super::{boot_id, flag, names, read_or_empty, rows, speech, text, Object, Tracker};
use crate::state::store;
use crate::{clock, pyjson};
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::io;

const AWAITING_ANSWER: &str = "awaiting-user-answer";
/// Time given to an agent's own finish announcement before this one replaces it.
const HOOK_WAIT_MICROS: i64 = 10_000_000;
/// Default time given to a live retargeted pane to respawn and emit its resumed turn.
const DEFAULT_RETARGET_HOLD_MICROS: i64 = 15_000_000;

/// What the transition file says should be announced.
#[derive(Debug, PartialEq)]
enum Claim {
    Covered,
    Nothing,
    /// The last agent finished.
    Finished,
    /// This agent finished last and its own announcement never came.
    Agent(String),
    /// The last agent stopped at its rate limit.
    Limited(Object),
}

/// Announce the end of all work when the agent table shows it for the first time.
/// Parameters: tracker - files and log; state - agent table, whose lock is held.
/// Returns: nothing, or the first file error.
pub fn announce(tracker: &Tracker, state: &Object) -> io::Result<()> {
    eprintln!("tracker=<tracker> state=<agents>");
    let now = clock::now_micros();
    let entries = running_entries(state, &read_or_empty(&tracker.root.join("agent_status_snapshot.json")), now);
    let voice = |token: &str| find(state, token).map_or("", |agent| text(agent, "voice"));
    match claim(&tracker.root, &entries, &awaited_hooks(state, &entries), now, None)? {
        Claim::Nothing | Claim::Covered => {}
        Claim::Finished => speech::all_finished(&tracker.root, "", ""),
        Claim::Agent(token) => {
            let message = find(state, &token).map_or_else(String::new, |agent| names::completion_text(tracker, agent));
            speech::all_finished(&tracker.root, &message, voice(&token));
        }
        Claim::Limited(row) => {
            let token = text(&row, "run_token");
            let voice = if agents(state).any(|(id, _)| id == token) { voice(token) } else { "" };
            speech::rate_limited(&tracker.root, &row, now, voice);
        }
    }
    eprintln!("None");
    Ok(())
}

/// List the live agents.
/// Parameters: state - agent table.
/// Returns: the agents by token.
fn agents(state: &Object) -> impl Iterator<Item = (&String, &Object)> {
    rows(state, "agents")
}

/// Find a live agent, or one that ended before its hook arrived.
/// Parameters: state - agent table; token - agent token.
/// Returns: the agent.
fn find<'a>(state: &'a Object, token: &str) -> Option<&'a Object> {
    agents(state).chain(rows(state, "retired_end_hook_agents")).find(|(id, _)| *id == token).map(|(_, agent)| agent)
}

/// Read a time field.
/// Parameters: row - agent or snapshot row; key - field name.
/// Returns: microseconds since the epoch, or None.
fn time(row: &Object, key: &str) -> Option<i64> {
    clock::parse_iso(text(row, key))
}

/// Combine the published status of agents with the newer facts in the agent table.
/// Parameters: state - agent table; snapshot - published status; now - current time.
/// Returns: one status row for each agent.
pub fn running_entries(state: &Object, snapshot: &Object, now: i64) -> Vec<Object> {
    eprintln!("state=<agents> snapshot=<status> now={now}");
    let mut observed = time(snapshot, "updated_at");
    let mut published: Vec<&Object> = snapshot.get("entries").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object).collect();
    // A status from before the last reboot describes agents that are gone.
    if observed.is_some_and(|at| at < now - uptime_micros()) {
        observed = None;
        published.clear();
    }
    let live = |row: &Object| agents(state).any(|(token, _)| Some(token.as_str()) == row.get("run_token").and_then(Value::as_str));
    let mut result: Vec<Object> = published.iter().filter(|row| !live(row)).map(|row| (*row).clone()).collect();
    let empty = Object::new();
    for (token, agent) in agents(state) {
        let row = published.iter().rev().find(|row| text(row, "run_token") == token && !token.is_empty()).copied().unwrap_or(&empty);
        result.push(agent_entry(token, agent, row, observed));
    }
    eprintln!("result=<status>");
    result
}

/// Read how long the computer has been running.
/// Parameters: none.
/// Returns: microseconds since boot, including sleep.
fn uptime_micros() -> i64 {
    let mut time = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: the pointer refers to a local value.
    unsafe { libc::clock_gettime(libc::CLOCK_BOOTTIME, &mut time) };
    time.tv_sec * 1_000_000 + time.tv_nsec / 1000
}

/// Identify a running turn observed directly by a provider independently of hooks.
/// Parameters: row - published lifecycle observation.
/// Returns: whether the provider reports ongoing work.
fn native_turn(row: &Object) -> bool {
    eprintln!("row=<status>");
    let result = text(row, "phase") == "RUNNING"
        && matches!(text(row, "phase_reason"), "opencode-native-turn" | "antigravity-native-turn");
    eprintln!("{result}");
    result
}

/// Decide whether a tracker row keeps the published snapshot's active-goal flag.
/// Parameters: agent - table row; row - published row, maybe empty; observed - time of the published status.
/// Returns: the active-goal flag from the newer source without dropping published goals before the first end hook.
fn published_goal_active(agent: &Object, row: &Object, observed: Option<i64>) -> bool {
    eprintln!("agent=<agent> row=<status> observed={observed:?}");
    let checked = time(agent, "goal_completion_checked_at");
    let use_published = !row.is_empty()
        && match (observed, checked) {
            (Some(seen), Some(checked)) => seen > checked,
            (Some(_), None) => row.contains_key("goal_active") && !flag(agent, "goal_completion_deferred"),
            _ => false,
        };
    let result = if use_published { flag(row, "goal_active") } else { flag(agent, "goal_completion_deferred") };
    eprintln!("{result}");
    result
}

/// Decide the status row of one agent.
/// Parameters: token - agent token; agent - table row; row - published row, maybe empty; observed - time of the published status.
/// Returns: the published row while it still holds, otherwise a row built from the table.
fn agent_entry(token: &str, agent: &Object, row: &Object, observed: Option<i64>) -> Object {
    eprintln!("token=<token> agent=<agent> row=<status> observed={observed:?}");
    let started = time(agent, "active_started_at");
    let newer = |at: Option<i64>| at.is_some_and(|at| observed.is_none_or(|seen| at > seen));
    let (newer_turn, newer_end) = (newer(started), newer(time(agent, "active_completed_at")));
    let (phase, reason) = (text(row, "phase"), text(row, "phase_reason"));
    let running = flag(agent, "active_turn") && (row.is_empty() || newer_turn || phase == "RUNNING");
    let at_capacity = row.get("model_at_capacity") == Some(&Value::Bool(true));
    let vibe_waits = text(row, "kind") == "vibe" && (reason == AWAITING_ANSWER || (phase == "RUNNING" && reason == "in-flight-footer"));
    let stopped = (phase == "RATE" && !at_capacity) || (flag(agent, "active_turn") && reason == AWAITING_ANSWER);
    // A restored wrapper may have no start hook for a provider-observed turn.
    if !newer_turn && ((!newer_end && (vibe_waits || at_capacity || native_turn(row))) || stopped) {
        eprintln!("result=<published status>");
        return row.clone();
    }
    let field = |key: &str| agent.get(key).cloned().unwrap_or(Value::Null);
    let mut result = Object::new();
    let mut set = |key: &str, value: Value| result.insert(key.into(), value);
    let limited = started.is_some() && agent.get("rate_limited_turn_at") == agent.get("active_started_at");
    if !running && limited {
        for (key, value) in row {
            set(key, value.clone());
        }
        set("run_token", token.into());
        set("phase", "RATE".into());
        set("kind", field("kind"));
        set("codex_instance", field("codex_instance"));
        set("turn_started_at", field("active_started_at"));
        set("rate_speech_deadline", field("rate_limited_turn_deadline"));
        eprintln!("result=<rate status>");
        return result;
    }
    let published = |key: &str| row.get(key).cloned().unwrap_or_else(|| "".into());
    set("run_token", token.into());
    if let Some(tmux) = row.get("tmux_name").filter(|value| !value.as_str().unwrap_or_default().is_empty()) {
        set("tmux_name", tmux.clone());
    }
    set("phase", if running { "RUNNING" } else { "DONE" }.into());
    set("kind", if flag(agent, "kind") { field("kind") } else { row.get("kind").cloned().unwrap_or(Value::Null) });
    set("active_turn", flag(agent, "active_turn").into());
    set("phase_reason", if newer_turn || reason == AWAITING_ANSWER { "".into() } else { published("phase_reason") });
    set("ready_completed_at", if newer_turn { "".into() } else { published("ready_completed_at") });
    set("goal_active", published_goal_active(agent, row, observed).into());
    eprintln!("result=<tracker status>");
    result
}

/// List the agents whose own finish announcement is still due.
/// Parameters: state - agent table; entries - status rows.
/// Returns: agent tokens with the start of their turn, newest first.
fn awaited_hooks(state: &Object, entries: &[Object]) -> Vec<(String, String)> {
    eprintln!("state=<agents> entries=<status>");
    let completed = |token: &str| {
        let finished = |row: &&Object| text(row, "phase") == "DONE" && matches!(text(row, "phase_reason"), "completed-footer" | "settled-empty-prompt");
        entries.iter().rev().filter(finished).find(|row| text(row, "run_token") == token).map(|row| text(row, "ready_completed_at"))
    };
    let mut all: Vec<(&String, &Object)> = rows(state, "retired_end_hook_agents").collect();
    for (token, agent) in agents(state) {
        match all.iter_mut().find(|(id, _)| *id == token) {
            Some(slot) => slot.1 = agent,
            None => all.push((token, agent)),
        }
    }
    all.retain(|(token, agent)| {
        flag(agent, "voice") && (flag(agent, "session_completion_pending_hook") || (flag(agent, "active_turn") && completed(token).is_some()))
    });
    all.sort_by_key(|(token, agent)| {
        let ended = if flag(agent, "session_completion_pending_hook") { text(agent, "active_completed_at") } else { completed(token).unwrap_or_default() };
        std::cmp::Reverse(if ended.is_empty() { text(agent, "active_started_at") } else { ended })
    });
    let result = all.into_iter().map(|(token, agent)| (token.clone(), text(agent, "active_started_at").to_string())).collect();
    eprintln!("result=<hooks>");
    result
}

/// Read the identifier of a status row.
/// Parameters: row - status row.
/// Returns: its run token, key or tmux name.
fn row_token(row: &Object) -> &str {
    ["run_token", "key", "tmux_name"].iter().map(|key| text(row, key)).find(|value| !value.is_empty()).unwrap_or_default()
}

/// List the rows that count as running.
/// Parameters: entries - status rows; was_running - whether work was running before; previous - tokens that were running.
/// Returns: the running tokens.
pub fn running_tokens(entries: &[Object], was_running: bool, previous: &[&str]) -> BTreeSet<String> {
    eprintln!("entries=<status> was_running={was_running} previous=<tokens>");
    let boot = clock::now_micros() - uptime_micros();
    let runs = |row: &&Object| {
        // A persisted busy interval can survive the process that started it.
        if native_turn(row) && time(row, "run_started_at").is_some_and(|start| start < boot) {
            return false;
        }
        let (phase, reason) = (text(row, "phase"), text(row, "phase_reason"));
        let continues = was_running && previous.contains(&row_token(row));
        let inferred = matches!(reason, "recent-pane-activity" | "empty-prompt-grace" | "inactive-shell-grace");
        row.get("model_at_capacity") == Some(&Value::Bool(true))
            || (flag(row, "active_turn") && !matches!(phase, "STOPPED" | "INTERRUPTED" | "RATE"))
            || (phase == "RUNNING" && (!inferred || continues))
            || (reason == AWAITING_ANSWER && continues)
            || (was_running && phase == "DONE" && flag(row, "goal_active") && text(row, "kind") != "vibe")
    };
    let result = entries.iter().filter(runs).map(|row| row_token(row).to_string()).collect();
    eprintln!("result=<tokens>");
    result
}

/// Check whether a newly respawned process has taken over or reached a terminal state for this pane.
/// Parameters: tmux_name - held pane name; hold - stored deadline and pre-respawn tokens;
/// entries - current status rows; running - tokens currently counted as running.
/// Returns: true once a post-respawn process is running or stopped/interrupted/rate-limited.
fn retarget_hold_resolved(
    tmux_name: &str,
    hold: &Object,
    entries: &[Object],
    running: &BTreeSet<String>,
) -> bool {
    eprintln!("tmux_name=<pane> hold=<hold> entries=<status> running=<tokens>");
    let old_tokens: BTreeSet<&str> = hold
        .get("old_tokens")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    let resolved = entries.iter().any(|row| {
        if text(row, "tmux_name") != tmux_name {
            return false;
        }
        let token = row_token(row);
        if token.is_empty() || old_tokens.contains(token) {
            return false;
        }
        let phase = text(row, "phase");
        let resumed = running.contains(token) && (phase == "RUNNING" || flag(row, "active_turn"));
        let terminal = matches!(phase, "STOPPED" | "INTERRUPTED" | "RATE");
        resumed || terminal
    });
    eprintln!("{resolved}");
    resolved
}

/// Retain unexpired retarget holds whose replacement process has not yet resumed or stopped.
/// Parameters: previous - stored transition ledger; entries - current status rows;
/// running - tokens currently counted as running; now - observation in epoch microseconds.
/// Returns: active retarget holds keyed by tmux name.
fn active_retarget_holds(
    previous: &Object,
    entries: &[Object],
    running: &BTreeSet<String>,
    now: i64,
) -> Object {
    eprintln!("previous=<ledger> entries=<status> running=<tokens> now={now}");
    let mut result = Object::new();
    for (tmux_name, value) in rows(previous, "retarget_holds") {
        let unexpired = time(value, "until").is_some_and(|until| until > now);
        if unexpired && !retarget_hold_resolved(tmux_name, value, entries, running) {
            result.insert(tmux_name.clone(), Value::Object(value.clone()));
        }
    }
    eprintln!("result=<holds>");
    result
}

/// Hold running-to-zero completion claims while a live pane restarts onto another account.
/// Parameters: root - tracker directory; tmux_name - restarted pane; now - observation in epoch microseconds;
/// duration_micros - hold duration in microseconds, or <= 0 to clear the hold for `tmux_name`.
/// Returns: nothing, or a file error.
pub fn hold_retarget(
    root: &std::path::Path,
    tmux_name: &str,
    now: i64,
    duration_micros: i64,
) -> io::Result<()> {
    eprintln!("root=<state> tmux_name=<pane> now={now} duration_micros={duration_micros}");
    if tmux_name.is_empty() {
        eprintln!("None");
        return Ok(());
    }
    let path = root.join("all-finished-transition.json");
    let _lock = store::lock(&path.with_extension("lock"))?;
    let boot = boot_id();
    let mut previous = read_or_empty(&path);
    if text(&previous, "boot_id") != boot {
        previous.clear();
    }
    let mut holds = Object::new();
    for (name, value) in rows(&previous, "retarget_holds") {
        if name != tmux_name && time(value, "until").is_some_and(|until| until > now) {
            holds.insert(name.clone(), Value::Object(value.clone()));
        }
    }
    if duration_micros > 0 {
        let mut old_tokens: BTreeSet<String> = previous
            .get("running_tokens")
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_str)
            .map(str::to_string)
            .collect();
        let snapshot = read_or_empty(&root.join("agent_status_snapshot.json"));
        for row in snapshot.get("entries").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object) {
            if text(row, "tmux_name") == tmux_name {
                let token = row_token(row);
                if !token.is_empty() {
                    old_tokens.insert(token.to_string());
                }
            }
        }
        let duration = duration_micros.min(DEFAULT_RETARGET_HOLD_MICROS * 4);
        holds.insert(
            tmux_name.to_string(),
            json!({
                "until": clock::iso_micros(now + duration),
                "old_tokens": old_tokens.into_iter().collect::<Vec<_>>(),
            }),
        );
    }
    previous.insert("boot_id".into(), boot.into());
    if holds.is_empty() {
        previous.remove("retarget_holds");
    } else {
        previous.insert("retarget_holds".into(), Value::Object(holds));
    }
    store::replace(&path, &path.with_extension("tmp"), &pyjson::dumps(&Value::Object(previous), None, true))?;
    eprintln!("None");
    Ok(())
}

/// Record the current status, and claim the announcement when all work just ended.
/// Parameters: root - tracker directory, entries - status rows, hooks - announcements still due,
/// now - observation in epoch microseconds, completed - end hook already delivered by the caller.
/// Returns: what this process must announce, or a file error.
fn claim(
    root: &std::path::Path, entries: &[Object], hooks: &[(String, String)], now: i64,
    completed: Option<&(String, String)>,
) -> io::Result<Claim> {
    eprintln!("root=<state> entries=<status> hooks=<pending> now={now} completed=<hook>");
    let path = root.join("all-finished-transition.json");
    let _lock = store::lock(&path.with_extension("lock"))?;
    let boot = boot_id();
    let mut previous = read_or_empty(&path);
    if text(&previous, "boot_id") != boot {
        previous.clear();
    }
    if completed.is_some_and(|(token, started)| {
        previous.get("covered_hooks").and_then(|covered| covered.get(token))
            .and_then(Value::as_str) == Some(started.as_str())
    }) {
        eprintln!("result=Covered");
        return Ok(Claim::Covered);
    }
    if time(&previous, "updated_at").is_some_and(|prior| now <= prior) {
        eprintln!("result=Nothing");
        return Ok(Claim::Nothing);
    }
    let was_running = flag(&previous, "running");
    let before: Vec<&str> = previous.get("running_tokens").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str).collect();
    let running = running_tokens(entries, was_running, &before);
    let holds = active_retarget_holds(&previous, entries, &running, now);
    let tokens: Vec<&str> = if running.is_empty() { before } else { running.iter().map(String::as_str).collect() };
    let table = |key: &str| previous.get(key).and_then(Value::as_object).cloned().unwrap_or_default();
    let (mut covered, mut limits) = (table("covered_hooks"), table("combined_rates"));
    let mut record = json!({"updated_at": clock::iso_micros(now), "running": !running.is_empty(), "running_tokens": tokens, "boot_id": boot});
    let limited = |row: &&Object| completed.is_none() && text(row, "phase") == "RATE" && row.get("rate_speech_deadline").is_some_and(|value| !value.is_null()) && tokens.contains(&row_token(row));
    let mut result = Claim::Nothing;
    if was_running && running.is_empty() {
        if !holds.is_empty() {
            record["running"] = true.into();
        } else {
            result = Claim::Finished;
            if let Some(row) = entries.iter().find(limited) {
                let token = text(row, "run_token");
                if let Some(started) = row.get("turn_started_at").filter(|_| !token.is_empty()) {
                    covered.insert(token.into(), started.clone());
                }
                let sessions: Vec<&str> = Some(text(row, "tmux_name")).filter(|name| !name.is_empty()).into_iter().collect();
                let (kind, instance) = speech::limited_account(row);
                limits.insert(format!("{kind}:{instance}"), json!({"announced_at": clock::iso_micros(now), "reset_at": row["rate_speech_deadline"], "sessions": sessions}));
                result = Claim::Limited(row.clone());
            } else if let Some((token, started)) = hooks.iter().find(|(token, started)| covered.get(token).and_then(Value::as_str) != Some(started)) {
                let since = time(&previous, "waiting_since").unwrap_or(now);
                if now - since < HOOK_WAIT_MICROS {
                    record["running"] = true.into();
                    record["waiting_since"] = clock::iso_micros(since).into();
                    result = Claim::Nothing;
                } else {
                    covered.insert(token.clone(), started.as_str().into());
                    result = Claim::Agent(token.clone());
                }
            }
        }
    }
    for (key, rows) in [("combined_rates", limits), ("covered_hooks", covered), ("retarget_holds", holds)] {
        if !rows.is_empty() {
            record[key] = Value::Object(rows);
        }
    }
    store::replace(&path, &path.with_extension("tmp"), &pyjson::dumps(&record, None, true))?;
    eprintln!("result=<claim>");
    Ok(result)
}
