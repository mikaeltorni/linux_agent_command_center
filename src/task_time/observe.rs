//! Measures the active time of a running plan from repeated looks at it.

use super::pace::Observed;
use super::{forecast, store, Completed, Plan, Sight, Task};
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Value};

/// Loaded monitors were measured looking up to 56 seconds apart.
const MAX_GAP: f64 = 90.0;

/// What the previous look saved.
struct Before {
    scope: String,
    dimensions: String,
    layout: String,
    last_at: f64,
    working: bool,
    done: i64,
    clock: Clock,
}

/// Measured time of a task.
#[derive(Clone, Copy)]
struct Clock {
    /// The whole task has been watched.
    covered: bool,
    active: f64,
    /// Time in the current action, and whether its start was seen.
    step: f64,
    step_known: bool,
    /// Completed actions and active time since watching last restarted.
    pace_done: i64,
    pace_active: f64,
}

/// Read the previous look at a session.
///
/// Parameters: db - database; session - session name.
/// Returns: the saved state, or None the first time.
fn before(db: &Connection, session: &str) -> rusqlite::Result<Option<Before>> {
    db.query_row("SELECT * FROM observations WHERE session=?", [session], |row| {
        let (done, pace_done): (i64, i64) = (row.get("done")?, row.get("pace_done")?);
        Ok(Before {
            scope: row.get("scope")?,
            dimensions: row.get("dimension_key")?,
            layout: row.get("stage_layout")?,
            last_at: row.get("last_at")?,
            working: row.get("working")?,
            done,
            clock: Clock {
                covered: row.get("covered")?,
                active: row.get("active")?,
                step: row.get("step_active")?,
                step_known: row.get("step_known")?,
                pace_done: if pace_done >= 0 { pace_done } else { done },
                pace_active: row.get("pace_active")?,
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

/// Start the clock of a plan that is seen for the first time.
///
/// Parameters: plan - current plan; sight - this look.
/// Returns: a clock that covers the task only when its start was recent.
fn first_clock(plan: &Plan, sight: &Sight) -> Clock {
    let gap = sight.started.map_or(0.0, |started| sight.now - started);
    let fresh = plan.done == 0 || (plan.done <= 1 && sight.started.is_some());
    let covered = sight.working && fresh && (0.0..=MAX_GAP).contains(&gap);
    let active = if covered { gap } else { 0.0 };
    let step_known = covered && plan.done == 0 && sight.started.is_some();
    Clock { covered, active, step: if step_known { active } else { 0.0 }, step_known, pace_done: plan.done, pace_active: 0.0 }
}

/// Advance the clock to this look, saving the cost of an action that finished.
///
/// Parameters: db - database; key - task identity; task - current plan; sight - this look; last - previous look.
/// Returns: the new clock, or a database error.
fn advance(db: &Connection, key: &str, task: &Task, sight: &Sight, last: &Before) -> rusqlite::Result<Clock> {
    let (plan, labels) = (&task.plan, &task.labels);
    let gap = sight.now - last.last_at;
    let close = (0.0..=MAX_GAP).contains(&gap);
    let mut clock = last.clock;
    // Time without work may pass unwatched.
    clock.covered &= close || (!last.working && gap >= 0.0);
    if gap < 0.0 || (last.working && !close) {
        forget(db, key)?;
        clock = Clock { pace_done: plan.done, pace_active: 0.0, step: 0.0, step_known: false, ..clock };
    }
    if last.working && close {
        clock.active += gap;
        clock.pace_active += gap;
        clock.step += gap;
    }
    if plan.done != last.done {
        let in_order = plan.actions.iter().take(plan.done as usize).all(|action| action.status == "complete");
        let finished = usize::try_from(last.done).ok().and_then(|index| plan.actions.get(index));
        if let Some(action) = finished.filter(|_| {
            clock.step_known && close && plan.done == last.done + 1 && in_order && clock.step > 0.0 && last.layout == plan.layout
        }) {
            let added = db.execute(
                "INSERT OR IGNORE INTO stage_samples (task_key,action_index,owner,seconds,project,kind,model,effort,recorded_at)
                 VALUES (?,?,?,?,?,?,?,?,?)",
                params![key, last.done, action.owner, clock.step, labels.project, labels.kind, labels.model,
                        labels.effort, sight.now])?;
            if added > 0 {
                db.execute("DELETE FROM stage_samples WHERE rowid NOT IN
                            (SELECT rowid FROM stage_samples ORDER BY recorded_at DESC LIMIT 2000)", [])?;
            }
        }
        clock.step_known = close && plan.done > last.done && in_order;
        clock.step = 0.0;
    }
    Ok(clock)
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
    let identity = |scope: &str| {
        format!("history:{}:{scope}", if sight.sample.is_empty() { &sight.session } else { &sight.sample })
    };
    let key = identity(&plan.scope);
    let clock = match before(db, &sight.session)? {
        None => first_clock(plan, sight),
        Some(last) if last.scope != plan.scope || last.dimensions != sight.dimensions || plan.done < last.done
            || (!last.layout.is_empty() && last.layout != plan.layout) => {
            // The old timing no longer fits. New work may still set the pace.
            forget(db, &identity(&last.scope))?;
            Clock { covered: false, active: 0.0, step: 0.0, step_known: false, pace_done: plan.done, pace_active: 0.0 }
        }
        Some(last) => advance(db, &key, task, sight, &last)?,
    };
    db.execute(
        "INSERT OR REPLACE INTO observations (session, scope, last_at, working, active, step_active, done, covered,
         dimension_key, pace_done, pace_active, stage_layout, step_known) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        params![sight.session, plan.scope, sight.now, sight.working, clock.active, clock.step, plan.done, clock.covered,
                sight.dimensions, clock.pace_done, clock.pace_active, plan.layout, clock.step_known])?;
    if plan.finished {
        db.execute("UPDATE stage_samples SET verified=1 WHERE task_key=?", [&key])?;
    }
    if plan.finished && clock.covered && clock.active > 0.0 {
        store::record(db, &Completed {
            key: key.clone(), seconds: clock.active, units: plan.total, per_task: false,
            labels: labels.clone(),
        })?;
    }
    let seen = if clock.covered {
        Observed { step: clock.step, active: Some(clock.active), completed: plan.done }
    } else {
        Observed { step: clock.step, active: Some(clock.pace_active), completed: plan.done - clock.pace_done }
    };
    let mut result = forecast::estimate(db, plan, labels, Some(seen))?;
    result["observed_active_seconds"] = json!(clock.active);
    forecast::remember(db, &key, plan, labels, clock.active, &result)?;
    eprintln!("result=<observed forecast>");
    Ok(result)
}
