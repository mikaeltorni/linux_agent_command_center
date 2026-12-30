//! Measures the active time of a running plan from repeated looks at it.

use crate::monitor_trace as eprintln;
use super::pace::Observed;
use super::schedule::{agent_name, PARENT_AGENT};
use super::{forecast, store, Action, Completed, Plan, Sight, Task};
use rusqlite::{params, Connection, OptionalExtension};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap};

/// Loaded monitors were measured looking up to 56 seconds apart.
const MAX_GAP: f64 = 90.0;

/// Active step timer for one agent lane.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct AgentStep {
    feature: String,
    owner: String,
    occurrence: usize,
    action_index: i64,
    elapsed: f64,
    known: bool,
}

/// Persisted tracking state for one agent lane.
#[derive(Clone, Debug, Default, Serialize, Deserialize)]
struct AgentTrack {
    step: Option<AgentStep>,
    done: usize,
}

/// What the previous look saved.
struct Before {
    scope: String,
    dimensions: String,
    layout: String,
    structural_layout: String,
    had_subagents: bool,
    last_at: f64,
    working: bool,
    done: i64,
    clock: Clock,
}

/// Measured time of a task.
#[derive(Clone)]
struct Clock {
    /// The whole task has been watched.
    covered: bool,
    /// Wall-clock active seconds.
    active: f64,
    /// Sum of active agent-work seconds across busy lanes.
    work_active: f64,
    /// Time in the primary current action, and whether its start was seen.
    step: f64,
    step_known: bool,
    /// Completed actions and active time since watching last restarted.
    pace_done: i64,
    pace_active: f64,
    pace_work_active: f64,
    /// Per-agent step timers and completed counts.
    agents: BTreeMap<String, AgentTrack>,
    /// Whether subagents participated in this run.
    had_subagents: bool,
}

/// Pair each action with its stable `(feature, owner, occurrence)` identity.
///
/// Parameters: actions - plan actions in order.
/// Returns: one `(feature, owner, occurrence)` key per action.
fn action_keys(actions: &[Action]) -> Vec<(&str, &str, usize)> {
    let mut counts: HashMap<(&str, &str), usize> = HashMap::new();
    actions
        .iter()
        .map(|action| {
            let entry = counts.entry((action.feature.as_str(), action.owner.as_str())).or_insert(0);
            let occurrence = *entry;
            *entry += 1;
            (action.feature.as_str(), action.owner.as_str(), occurrence)
        })
        .collect()
}

/// Build fresh per-agent tracks from the current plan without carrying prior elapsed time.
///
/// Parameters: plan - current plan; start_known - whether newly observed in-progress starts are trustworthy.
/// Returns: per-agent step and completion tracks.
fn initial_agents(plan: &Plan, start_known: bool) -> BTreeMap<String, AgentTrack> {
    eprintln!("actions={} start_known={start_known}", plan.actions.len());
    let keys = action_keys(&plan.actions);
    let mut tracks: BTreeMap<String, AgentTrack> = BTreeMap::new();
    for (index, (action, (feature, owner, occurrence))) in plan.actions.iter().zip(keys).enumerate() {
        let lane = agent_name(action).to_string();
        let track = tracks.entry(lane).or_default();
        if action.status == "complete" {
            track.done += 1;
        } else if action.status == "in_progress" && track.step.is_none() {
            track.step = Some(AgentStep {
                feature: feature.to_string(),
                owner: owner.to_string(),
                occurrence,
                action_index: index as i64,
                elapsed: 0.0,
                known: start_known,
            });
        }
    }
    eprintln!("lanes={}", tracks.len());
    tracks
}

/// Read the previous look at a session.
///
/// Parameters: db - database; session - session name.
/// Returns: the saved state, or None the first time.
fn before(db: &Connection, session: &str) -> rusqlite::Result<Option<Before>> {
    db.query_row("SELECT * FROM observations WHERE session=?", [session], |row| {
        let (done, pace_done): (i64, i64) = (row.get("done")?, row.get("pace_done")?);
        let active: f64 = row.get("active")?;
        let pace_active: f64 = row.get("pace_active")?;
        let raw_work: f64 = row.get("work_active")?;
        let raw_pace_work: f64 = row.get("pace_work_active")?;
        let raw_agents: String = row.get("agent_steps")?;
        let agents: BTreeMap<String, AgentTrack> =
            if raw_agents.is_empty() { BTreeMap::new() } else { serde_json::from_str(&raw_agents).unwrap_or_default() };
        let had_subagents: bool = row.get::<_, i64>("had_subagents")? != 0;
        Ok(Before {
            scope: row.get("scope")?,
            dimensions: row.get("dimension_key")?,
            layout: row.get("stage_layout")?,
            structural_layout: row.get("structural_layout")?,
            had_subagents,
            last_at: row.get("last_at")?,
            working: row.get("working")?,
            done,
            clock: Clock {
                covered: row.get("covered")?,
                active,
                work_active: if raw_work >= 0.0 { raw_work } else { active },
                step: row.get("step_active")?,
                step_known: row.get("step_known")?,
                pace_done: if pace_done >= 0 { pace_done } else { done },
                pace_active,
                pace_work_active: if raw_pace_work >= 0.0 { raw_pace_work } else { pace_active },
                agents,
                had_subagents,
            },
        })
    }).optional()
}

/// Forget unconfirmed timing after a gap or a changed plan.
///
/// Parameters: db - database; key - task identity.
/// Returns: nothing, or a database error.
fn forget(db: &Connection, key: &str) -> rusqlite::Result<()> {
    db.execute("DELETE FROM forecasts WHERE task_key=? AND actual_seconds IS NULL", [key])?;
    db.execute("DELETE FROM stage_samples WHERE task_key=? AND verified=0", [key])?;
    Ok(())
}

/// Record one observed single-action stage sample and bound table size.
///
/// Parameters: db - transaction; key - task identity; action_index - step index; owner - stage bucket;
///     seconds - active duration; task - current labels; now - observation epoch.
/// Returns: nothing, or a database error.
fn record_stage_sample(
    db: &Connection, key: &str, action_index: i64, owner: &str, seconds: f64, task: &Task, now: f64,
) -> rusqlite::Result<()> {
    eprintln!("action_index={action_index} owner={owner} seconds={seconds}");
    let labels = &task.labels;
    let added = db.execute(
        "INSERT OR IGNORE INTO stage_samples (task_key,action_index,owner,seconds,project,kind,model,effort,recorded_at)
         VALUES (?,?,?,?,?,?,?,?,?)",
        params![key, action_index, owner, seconds, labels.project, labels.kind, labels.model, labels.effort, now],
    )?;
    if added > 0 {
        db.execute(
            "DELETE FROM stage_samples WHERE rowid NOT IN
             (SELECT rowid FROM stage_samples ORDER BY recorded_at DESC LIMIT 2000)",
            [],
        )?;
    }
    eprintln!("added={added}");
    Ok(())
}

/// Start the clock of a plan that is seen for the first time.
///
/// Parameters: plan - current plan; sight - this look; has_subagents - whether subagents are present.
/// Returns: a clock that covers the task only when its start was recent.
fn first_clock(plan: &Plan, sight: &Sight, has_subagents: bool) -> Clock {
    eprintln!("done={} has_subagents={has_subagents}", plan.done);
    let gap = sight.started.map_or(0.0, |started| sight.now - started);
    let fresh = plan.done == 0 || (plan.done <= 1 && sight.started.is_some());
    let covered = sight.working && fresh && (0.0..=MAX_GAP).contains(&gap);
    let active = if covered { gap } else { 0.0 };
    let step_known = covered && plan.done == 0 && sight.started.is_some();
    let mut agents = initial_agents(plan, step_known);
    if step_known {
        for track in agents.values_mut() {
            if let Some(step) = &mut track.step {
                step.elapsed = active;
            }
        }
    }
    let busy = agents.values().filter(|track| track.step.is_some()).count().max(1);
    let clock = Clock {
        covered,
        active,
        work_active: active * busy as f64,
        step: if step_known { active } else { 0.0 },
        step_known,
        pace_done: plan.done,
        pace_active: 0.0,
        pace_work_active: 0.0,
        agents,
        had_subagents: has_subagents,
    };
    eprintln!("covered={}", clock.covered);
    clock
}

/// Update per-agent timers, detect single-step completions per lane, and record stage samples.
///
/// Parameters: db - transaction; key - task identity; task - current plan; sight - this look;
///     clock - mutable clock with already-incremented active timers; close - gap within MAX_GAP;
///     record_stages - whether stage samples may be saved on this transition.
/// Returns: nothing, or a database error.
fn update_agent_tracks(
    db: &Connection, key: &str, task: &Task, sight: &Sight, clock: &mut Clock, close: bool, record_stages: bool,
) -> rusqlite::Result<()> {
    eprintln!("lanes={} close={close} record_stages={record_stages}", clock.agents.len());
    let plan = &task.plan;
    let keys = action_keys(&plan.actions);
    let mut by_key: HashMap<(&str, &str, usize), (usize, &Action)> = HashMap::new();
    let mut done_by_agent: HashMap<&str, usize> = HashMap::new();
    let mut active_by_agent: BTreeMap<String, (usize, &str, &str, usize)> = BTreeMap::new();
    for (index, (action, key_tuple)) in plan.actions.iter().zip(keys).enumerate() {
        by_key.insert(key_tuple, (index, action));
        let lane = agent_name(action);
        if action.status == "complete" {
            *done_by_agent.entry(lane).or_insert(0) += 1;
        } else if action.status == "in_progress" && !active_by_agent.contains_key(lane) {
            active_by_agent.insert(lane.to_string(), (index, key_tuple.0, key_tuple.1, key_tuple.2));
        }
    }
    let mut next_agents: BTreeMap<String, AgentTrack> = BTreeMap::new();
    let mut lanes: Vec<String> = clock.agents.keys().cloned().collect();
    for lane in active_by_agent.keys().chain(done_by_agent.keys().map(|s| (*s).to_string()).collect::<Vec<_>>().iter()) {
        if !lanes.contains(lane) {
            lanes.push(lane.clone());
        }
    }
    for lane in lanes {
        let prev = clock.agents.get(&lane);
        let curr_done = done_by_agent.get(lane.as_str()).copied().unwrap_or(0);
        let prev_done = prev.map_or(0, |track| track.done);
        let mut next_step: Option<AgentStep> = None;
        if let Some(prev_step) = prev.and_then(|track| track.step.as_ref()) {
            let lookup = (prev_step.feature.as_str(), prev_step.owner.as_str(), prev_step.occurrence);
            if let Some(&(index, action)) = by_key.get(&lookup) {
                if action.status == "in_progress" && agent_name(action) == lane {
                    next_step = Some(AgentStep { action_index: index as i64, ..prev_step.clone() });
                } else if action.status == "complete"
                    && record_stages
                    && prev_step.known
                    && close
                    && prev_step.elapsed > 0.0
                    && curr_done == prev_done + 1
                {
                    record_stage_sample(db, key, index as i64, &prev_step.owner, prev_step.elapsed, task, sight.now)?;
                }
            }
        }
        if next_step.is_none() {
            if let Some(&(index, feature, owner, occurrence)) = active_by_agent.get(&lane) {
                next_step = Some(AgentStep {
                    feature: feature.to_string(),
                    owner: owner.to_string(),
                    occurrence,
                    action_index: index as i64,
                    elapsed: 0.0,
                    known: close,
                });
            }
        }
        next_agents.insert(lane, AgentTrack { step: next_step, done: curr_done });
    }
    clock.agents = next_agents;
    clock.step = clock
        .agents
        .values()
        .find_map(|track| track.step.as_ref().map(|step| step.elapsed))
        .unwrap_or(0.0);
    clock.step_known = clock
        .agents
        .values()
        .any(|track| track.step.as_ref().is_some_and(|step| step.known));
    eprintln!("next_lanes={}", clock.agents.len());
    Ok(())
}

/// Advance the clock to this look, saving the cost of an action that finished.
///
/// Parameters: db - database; key - task identity; task - current plan; sight - this look;
///     last - previous look; had_subagents - whether parallel lanes are active or were used;
///     structural_reset - whether plan structure changed while preserving untouched running lanes.
/// Returns: the new clock, or a database error.
fn advance(
    db: &Connection, key: &str, task: &Task, sight: &Sight, last: &Before,
    had_subagents: bool, structural_reset: bool,
) -> rusqlite::Result<Clock> {
    eprintln!("had_subagents={had_subagents} structural_reset={structural_reset}");
    let plan = &task.plan;
    let gap = sight.now - last.last_at;
    let close = (0.0..=MAX_GAP).contains(&gap);
    let mut clock = last.clock.clone();
    clock.had_subagents = had_subagents;
    // Time without work may pass unwatched.
    clock.covered &= close || (!last.working && gap >= 0.0);
    if gap < 0.0 || (last.working && !close) {
        forget(db, key)?;
        clock = Clock {
            covered: clock.covered,
            active: clock.active,
            work_active: clock.work_active,
            step: 0.0,
            step_known: false,
            pace_done: plan.done,
            pace_active: 0.0,
            pace_work_active: 0.0,
            agents: initial_agents(plan, false),
            had_subagents,
        };
    } else if structural_reset {
        clock.covered = false;
        clock.pace_done = plan.done;
        clock.pace_active = 0.0;
        clock.pace_work_active = 0.0;
    }
    if last.working && close {
        let busy = if had_subagents {
            clock.agents.values().filter(|track| track.step.is_some()).count().max(1)
        } else {
            1
        };
        clock.active += gap;
        clock.pace_active += gap;
        clock.work_active += gap * busy as f64;
        clock.pace_work_active += gap * busy as f64;
        clock.step += gap;
        for track in clock.agents.values_mut() {
            if let Some(step) = &mut track.step {
                step.elapsed += gap;
            }
        }
    }
    if had_subagents {
        update_agent_tracks(db, key, task, sight, &mut clock, close, !structural_reset)?;
    } else if plan.done != last.done {
        let in_order = plan.actions.iter().take(plan.done as usize).all(|action| action.status == "complete");
        let finished = usize::try_from(last.done).ok().and_then(|index| plan.actions.get(index));
        if let Some(action) = finished.filter(|_| {
            clock.step_known && close && plan.done == last.done + 1 && in_order && clock.step > 0.0 && last.layout == plan.layout
        }) {
            record_stage_sample(db, key, last.done, &action.owner, clock.step, task, sight.now)?;
        }
        clock.step_known = close && plan.done > last.done && in_order;
        clock.step = 0.0;
        clock.agents = initial_agents(plan, clock.step_known);
    } else if clock.agents.is_empty() {
        clock.agents = initial_agents(plan, clock.step_known);
    }
    eprintln!("active={} work_active={}", clock.active, clock.work_active);
    Ok(clock)
}

/// Resolve the effective task scope and updated clock from the prior observation.
///
/// Parameters: db - database transaction; task - current plan; sight - this look;
///     previous - prior observation row, if any; has_subagents - whether subagents are active now.
/// Returns: `(effective_scope, updated_clock)` or a database error.
fn transition_clock(
    db: &Connection, task: &Task, sight: &Sight, previous: Option<Before>, has_subagents: bool,
) -> rusqlite::Result<(String, Clock)> {
    eprintln!("has_prior={} has_subagents={has_subagents}", previous.is_some());
    let plan = &task.plan;
    let identity = |scope: &str| {
        super::history::key(if sight.sample.is_empty() { &sight.session } else { &sight.sample }, scope)
    };
    let had_subagents = has_subagents || previous.as_ref().is_some_and(|last| last.had_subagents);
    let structural_same = |last: &Before| {
        !last.structural_layout.is_empty()
            && !plan.structural_layout.is_empty()
            && last.structural_layout == plan.structural_layout
    };
    let reset_clock = |subagents: bool| Clock {
        covered: false, active: 0.0, work_active: 0.0, step: 0.0, step_known: false,
        pace_done: plan.done, pace_active: 0.0, pace_work_active: 0.0,
        agents: initial_agents(plan, false), had_subagents: subagents,
    };
    let result = match previous {
        None => (plan.scope.clone(), first_clock(plan, sight, has_subagents)),
        Some(last) if last.dimensions != sight.dimensions || plan.done < last.done => {
            forget(db, &identity(&last.scope))?;
            (plan.scope.clone(), reset_clock(had_subagents))
        }
        Some(last) if !had_subagents
            && (last.scope != plan.scope || (!last.layout.is_empty() && last.layout != plan.layout)) =>
        {
            forget(db, &identity(&last.scope))?;
            (plan.scope.clone(), reset_clock(false))
        }
        Some(last) if had_subagents && !structural_same(&last) && last.scope != plan.scope => {
            forget(db, &identity(&last.scope))?;
            let clock = advance(db, &identity(&plan.scope), task, sight, &last, true, true)?;
            (plan.scope.clone(), clock)
        }
        Some(last) => {
            let scope = if had_subagents && structural_same(&last) { last.scope.clone() } else { plan.scope.clone() };
            let clock = advance(db, &identity(&scope), task, sight, &last, had_subagents, false)?;
            (scope, clock)
        }
    };
    eprintln!("covered={} active={}", result.1.covered, result.1.active);
    Ok(result)
}

/// Learn from a look at a running plan and estimate the rest.
///
/// Parameters: db - database inside a transaction; task - current plan; sight - this look.
/// Returns: the estimate with the measured active seconds.
pub fn observe(db: &Connection, task: &Task, sight: &Sight) -> rusqlite::Result<Value> {
    eprintln!("db=<connection> task=<private plan> sight=<private observation>");
    let (plan, labels) = (&task.plan, &task.labels);
    if sight.session.is_empty() || plan.total == 0 || !plan.has_steps {
        let result = forecast::estimate(db, plan, labels, None)?;
        eprintln!("result=<forecast>");
        return Ok(result);
    }
    let has_subagents = plan.actions.iter().any(|action| agent_name(action) != PARENT_AGENT)
        || plan.active_subagents > 0;
    let previous = before(db, &sight.session)?;
    let (effective_scope, clock) = transition_clock(db, task, sight, previous, has_subagents)?;
    let key = super::history::key(if sight.sample.is_empty() { &sight.session } else { &sight.sample }, &effective_scope);
    let agent_json = serde_json::to_string(&clock.agents).unwrap_or_default();
    db.execute(
        "INSERT OR REPLACE INTO observations (session, scope, last_at, working, active, step_active, done, covered,
         dimension_key, pace_done, pace_active, stage_layout, step_known, work_active, pace_work_active,
         agent_steps, structural_layout, had_subagents)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        params![sight.session, effective_scope, sight.now, sight.working, clock.active, clock.step, plan.done,
                clock.covered, sight.dimensions, clock.pace_done, clock.pace_active, plan.layout, clock.step_known,
                clock.work_active, clock.pace_work_active, agent_json, plan.structural_layout,
                i64::from(clock.had_subagents)],
    )?;
    if plan.finished {
        db.execute("UPDATE stage_samples SET verified=1 WHERE task_key=?", [&key])?;
    }
    if plan.finished && clock.covered && clock.work_active > 0.0 {
        store::record(db, &Completed {
            key: key.clone(), seconds: clock.work_active, units: plan.total, per_task: false,
            labels: labels.clone(),
        })?;
    }
    let agent_steps: BTreeMap<String, f64> = if clock.had_subagents {
        clock.agents.iter().filter_map(|(lane, track)| track.step.as_ref().map(|step| (lane.clone(), step.elapsed))).collect()
    } else {
        BTreeMap::new()
    };
    let (active_span, completed_span, work_span) = if clock.covered {
        (clock.active, plan.done, clock.work_active)
    } else {
        (clock.pace_active, plan.done - clock.pace_done, clock.pace_work_active)
    };
    let seen = Observed {
        step: clock.step, active: Some(active_span), completed: completed_span,
        agent_steps, work_active: Some(work_span),
    };
    let mut result = forecast::estimate(db, plan, labels, Some(seen))?;
    result["observed_active_seconds"] = json!(clock.active);
    forecast::remember(db, &key, plan, labels, clock.active, &result)?;
    eprintln!("result=<observed forecast>");
    Ok(result)
}
