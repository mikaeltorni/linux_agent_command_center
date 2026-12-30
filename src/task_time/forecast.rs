//! Estimates the time left in a plan, corrected by how earlier estimates turned out.

use crate::monitor_trace as eprintln;
use super::cohort::{matching, median, stage_profiles, task_rates, Profiles, Rates, Tags};
use super::pace::{adaptive_plan, quartiles, staged, sum, Observed, Timing};
use super::{store, Labels, Plan, MIN_SAMPLES};
use rusqlite::{params, Connection};
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, HashSet};

/// Stage timing is called uncertain below this many tasks.
const CONFIDENT_SAMPLES: usize = 10;

/// A saved estimate whose outcome is known.
struct Outcome {
    tags: Tags,
    task: String,
    bucket: String,
    /// Real remaining time at the task's original rate.
    value: f64,
}

/// Round a duration up to whole minutes.
///
/// Parameters: seconds - duration.
/// Returns: text such as `1h 5m`.
fn label(seconds: i64) -> String {
    let minutes = (seconds as f64 / 60.0).ceil().max(1.0) as i64;
    match (minutes / 60, minutes % 60) {
        (0, minutes) => format!("{minutes}m"),
        (hours, 0) => format!("{hours}h"),
        (hours, minutes) => format!("{hours}h {minutes}m"),
    }
}

/// Name the part of the plan that has been reached.
///
/// Parameters: done - completed actions; total - all actions.
/// Returns: the group in which estimates are compared.
pub fn bucket(done: i64, total: i64) -> &'static str {
    match () {
        () if done == 0 => "early",
        () if total - done <= 1 => "last",
        () if done * 3 < total => "first third",
        () if done * 3 >= total * 2 => "last third",
        () => "middle",
    }
}

/// Learn how much longer similar tasks took than estimated.
///
/// Every finished task has one vote. The upper quartile is used because the
/// median would be too short for half of the tasks.
///
/// Parameters: db - database; labels - current task; reached - part of the plan;
///     unit_rate - current rate; history - source of the rate.
/// Returns: the correction and the number of tasks behind it.
fn calibration(db: &Connection, labels: &Labels, reached: &str, unit_rate: f64, history: &str) -> rusqlite::Result<(f64, usize)> {
    let mut query = db.prepare(
        "SELECT f.*, s.units AS sample_units, s.per_task AS sample_per_task
         FROM forecasts f LEFT JOIN samples s ON s.sample_key=f.task_key
         WHERE f.history_kind=? AND f.actual_seconds>0
         ORDER BY f.recorded_at DESC LIMIT 2000")?;
    let rows: Vec<Outcome> = query.query_map([history], |row| {
        let count = |name: &str| row.get::<_, Option<i64>>(name).map(|value| value.unwrap_or(0));
        let (planned, units) = (count("total_steps")?, count("sample_units")?);
        // Old rows lack the plan size. Only the same task's sample can prove it.
        let total = if planned != 0 { planned } else if count("sample_per_task")? == 0 { units } else { 0 };
        let saved: Option<String> = row.get("bucket")?;
        let actual: f64 = row.get("actual_seconds")?;
        let (rate, raw): (Option<f64>, Option<f64>) = (row.get("unit_rate")?, row.get("raw_seconds")?);
        Ok(Outcome {
            tags: store::tags(row)?,
            task: row.get("task_key")?,
            bucket: if total != 0 { bucket(count("done")?, total).into() }
                else { saved.filter(|name| name == "early" || name == "last").unwrap_or_default() },
            // Using the original rate keeps a changing rate from being corrected twice.
            value: actual * rate.unwrap_or(f64::NAN) / raw.unwrap_or(f64::NAN),
        })
    })?.collect::<rusqlite::Result<_>>()?;
    let rows = rows.iter().filter(|row| row.bucket == reached).collect();
    let (_, cohort) = matching(rows, labels, |row: &Outcome| &row.tags, Some(|row| &row.task));
    let mut tasks: BTreeMap<&str, Vec<f64>> = BTreeMap::new();
    for row in cohort.into_iter().filter(|row| row.value.is_finite() && row.value > 0.0) {
        tasks.entry(&row.task).or_default().push(row.value);
    }
    let votes: Vec<f64> = tasks.values().map(|values| median(values)).collect();
    let correction = if votes.len() >= MIN_SAMPLES { quartiles(&votes).1 / unit_rate } else { 1.0 };
    Ok((correction, votes.len()))
}

/// Estimate the rest of every active feature using its own sequential remaining actions.
///
/// Parameters: plan - current plan; timing - uncorrected estimate; seconds - corrected whole plan;
///     correction - multiplier; confidence - trust in the whole estimate.
/// Returns: estimates keyed by active feature name, empty between features.
fn feature_estimates(plan: &Plan, timing: &Timing, seconds: i64, correction: f64, confidence: &str) -> Value {
    eprintln!("seconds={seconds} correction={correction} confidence={confidence}");
    let targets: Vec<&super::Feature> = if !plan.active_features.is_empty() {
        plan.active_features.iter().collect()
    } else {
        plan.feature.iter().collect()
    };
    if targets.is_empty() {
        eprintln!("{{}}");
        return json!({});
    }
    let is_staged = timing.total.is_some();
    let has_actions = !timing.actions.is_empty();
    let mut result = Map::new();
    for target in targets {
        let raw = if has_actions {
            sum(timing.actions.iter().filter(|row| row.action.feature == target.name).map(|row| row.seconds))
        } else {
            let others = (plan.total - plan.done).max(0) - target.remaining;
            timing.remaining - others as f64 * (timing.unit_rate * timing.pace)
        };
        let feature_seconds = seconds.min(((raw * correction).ceil() as i64).max(0));
        result.insert(target.name.clone(), json!({
            "status": "estimated", "remaining_seconds": feature_seconds, "remaining_steps": target.remaining,
            "label": format!("~{} left", label(feature_seconds)),
            "basis": if is_staged { "measured workflow stages" } else { "apportioned workflow pace" },
            "confidence": confidence,
        }));
    }
    let value = Value::Object(result);
    eprintln!("features={}", value.as_object().map_or(0, Map::len));
    value
}

/// Build the default unavailable estimate envelope for a plan.
///
/// Parameters: plan - current plan; labels - project, harness, model and effort.
/// Returns: base JSON payload before history lookup.
fn empty_estimate(plan: &Plan, labels: &Labels) -> Value {
    eprintln!("done={} total={}", plan.done, plan.total);
    let result = json!({
        "remaining_seconds": null, "estimated_active_seconds": null, "lower_seconds": null, "upper_seconds": null,
        "sample_count": 0, "basis": "", "history_kind": "", "status": "unavailable", "label": "",
        "model": labels.model, "reasoning_effort": labels.effort,
        "remaining_steps": (plan.total - plan.done).max(0), "total_steps": plan.total, "method": "adaptive empirical timing",
        "calibration_sample_count": 0, "calibration_multiplier": 1.0, "calibration_target": "upper quartile",
        "feature_estimates": {}, "stage_sample_counts": {}, "pace_multiplier": 1.0, "pace_sample_steps": 0,
        "tail_exceeded": false, "confidence": "low",
    });
    eprintln!("result=<empty estimate>");
    result
}

/// Choose live-pace fallback rates and calculate staged or adaptive timing.
///
/// Parameters: plan - current plan; rates - historical rate cohort; profiles - stage profiles;
///     use_stages - whether stage profiles are available; seen - observed work.
/// Returns: timing with updated rates, or None while still learning.
fn resolve_timing(
    plan: &Plan, rates: &mut Rates, profiles: &Profiles, use_stages: bool, seen: &Observed,
) -> Option<Timing> {
    eprintln!("use_stages={use_stages} rates={}", rates.values.len());
    if rates.values.is_empty() && use_stages {
        rates.values.clone_from(&profiles.tasks);
        rates.basis = "verified stages".into();
    }
    if rates.values.is_empty() {
        let finished = seen.finished_work_seconds();
        let trusted = seen.work_active.or(seen.active).is_some_and(|active| active.is_finite());
        if seen.completed <= 0 || !trusted || finished <= 0.0 {
            eprintln!("None");
            return None;
        }
        rates.values = vec![finished / seen.completed as f64];
        rates.basis = "current workflow".into();
        rates.history = "live pace".into();
    }
    let by_stage = if use_stages {
        staged(&plan.actions, profiles, &rates.values, seen, plan.active_subagents)
    } else {
        None
    };
    let timing = match by_stage {
        Some(timing) => {
            rates.history = "workflow stages".into();
            timing
        }
        None => adaptive_plan(&plan.actions, &rates.values, seen, plan.active_subagents),
    };
    eprintln!("remaining={}", timing.remaining);
    Some(timing)
}

/// Estimate the active time left in a plan.
///
/// Parameters: db - database; plan - current plan; labels - its project, harness, model and effort;
///     seen - observed work, or None for a plan that is not watched.
/// Returns: the estimate as the status programs publish it.
pub fn estimate(db: &Connection, plan: &Plan, labels: &Labels, seen: Option<Observed>) -> rusqlite::Result<Value> {
    eprintln!("done={} total={} active_subagents={}", plan.done, plan.total, plan.active_subagents);
    let (done, total) = (plan.done, plan.total);
    let mut result = empty_estimate(plan, labels);
    if total == 0 || !plan.has_steps {
        eprintln!("status=unavailable");
        return Ok(result);
    }
    if plan.finished {
        result["remaining_seconds"] = json!(0);
        result["status"] = json!("complete");
        eprintln!("status=complete");
        return Ok(result);
    }
    let seen = seen.unwrap_or(Observed { step: 0.0, active: None, completed: done, ..Observed::default() });
    let seen = Observed { step: seen.step.max(0.0), completed: seen.completed.max(0), ..seen };
    let mut rates = task_rates(&store::samples(db, labels)?, total, labels);
    let owners: HashSet<&str> = plan.actions.iter().map(|action| action.owner.as_str()).collect();
    let profiles = stage_profiles(&store::stage_samples(db, labels)?, &owners, labels);
    result["sample_count"] = json!(rates.samples);
    result["stage_sample_counts"] = json!(profiles.counts);
    let use_stages = !profiles.owners.is_empty() && done < total;
    let Some(timing) = resolve_timing(plan, &mut rates, &profiles, use_stages, &seen) else {
        result["status"] = json!("learning");
        eprintln!("status=learning");
        return Ok(result);
    };
    // Earlier errors of average actions say nothing about stage or live timing.
    let (correction, votes) = if use_stages || rates.history == "live pace" {
        (1.0, 0)
    } else {
        let units = if rates.history == "task totals" { total as f64 } else { 1.0 };
        calibration(db, labels, bucket(done, total), timing.unit_rate * units, &rates.history)?
    };
    let seconds = timing.remaining * correction;
    let whole = match seen.active {
        Some(active) => active + seconds,
        None => timing.total.or(timing.whole_makespan).unwrap_or(timing.unit_rate * timing.pace * total as f64) * correction,
    };
    let uncertain = use_stages && plan.actions.iter().any(|action| {
        action.is_open() && profiles.counts.get(&action.owner).is_none_or(|count| *count < CONFIDENT_SAMPLES)
    });
    let confidence = if timing.tail || rates.samples < CONFIDENT_SAMPLES || uncertain { "low" } else { "historical" };
    let remaining = seconds.ceil() as i64;
    for (name, value) in [
        ("baseline_remaining_seconds", json!(timing.remaining)),
        ("unit_rate", json!(timing.unit_rate)),
        ("pace_multiplier", json!(timing.pace)),
        ("tail_exceeded", json!(timing.tail)),
        ("lower_seconds", json!((timing.lower * correction).max(0.0).floor() as i64)),
        ("upper_seconds", json!(seconds.max(timing.upper * correction).ceil() as i64)),
        ("basis", json!(rates.basis)),
        ("history_kind", json!(rates.history)),
        ("estimated_active_seconds", json!(whole.ceil() as i64)),
        ("calibration_sample_count", json!(votes)),
        ("calibration_multiplier", json!(correction)),
        ("pace_sample_steps", json!(if seen.active.is_some() { seen.completed } else { 0 })),
        ("confidence", json!(confidence)),
        ("status", json!("estimated")),
        ("remaining_seconds", json!(remaining)),
        ("label", json!(format!("~{} left", label(remaining)))),
        ("feature_estimates", feature_estimates(plan, &timing, remaining, correction, confidence)),
    ] {
        result[name] = value;
    }
    if let Some(total) = timing.total {
        result["estimated_total_baseline_seconds"] = json!(total);
        result["action_estimates"] = timing.actions.iter().map(|row| {
            let mut value = json!(row.action);
            value["seconds"] = json!(row.seconds);
            value["stage_measured"] = json!(row.measured);
            value
        }).collect();
    }
    eprintln!("remaining={remaining}");
    Ok(result)
}

/// Save an estimate, or the real outcome of the saved ones.
///
/// Parameters: db - database; task - task identity; plan - current plan; labels - its labels;
///     active - measured wall-clock seconds; result - estimate.
/// Returns: nothing, or a database error.
pub fn remember(db: &Connection, task: &str, plan: &Plan, labels: &Labels, active: f64, result: &Value) -> rusqlite::Result<()> {
    if result["status"] == "complete" {
        db.execute("UPDATE forecasts SET actual_seconds=max(0, ?-active) WHERE task_key=? AND actual_seconds IS NULL",
                   params![active, task])?;
    } else if result["status"] == "estimated" {
        let number = |name: &str| result[name].as_f64();
        let units = if result["history_kind"] == "task totals" { plan.total as f64 } else { 1.0 };
        let added = db.execute(
            "INSERT OR IGNORE INTO forecasts (task_key,done,bucket,project,kind,model,effort,active,raw_seconds,
             unit_rate,recorded_at,history_kind,predicted_seconds,total_steps) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            params![task, plan.done, bucket(plan.done, plan.total), labels.project, labels.kind, labels.model,
                    labels.effort, active, number("baseline_remaining_seconds"),
                    number("unit_rate").map(|rate| rate * units), store::now(), result["history_kind"].as_str(),
                    number("remaining_seconds"), plan.total])?;
        if added > 0 {
            db.execute("DELETE FROM forecasts WHERE rowid NOT IN
                        (SELECT rowid FROM forecasts ORDER BY recorded_at DESC LIMIT 2000)", [])?;
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::eprintln;

    /// Durations round up and drop empty parts.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn labels_round_up() {
        eprintln!("parameters=none");
        for (seconds, expected) in [(0, "1m"), (61, "2m"), (3600, "1h"), (3601, "1h 1m")] {
            assert_eq!(label(seconds), expected);
        }
        eprintln!("None");
    }

    /// Every part of a plan has its own group.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn plan_parts_are_separate() {
        eprintln!("parameters=none");
        let found: Vec<&str> = [(0, 9), (2, 9), (3, 9), (6, 9), (8, 9)].map(|(done, total)| bucket(done, total)).into();
        assert_eq!(found, ["early", "first third", "middle", "last third", "last"]);
        eprintln!("None");
    }
}
