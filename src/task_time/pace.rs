//! Turns measured rates and the current pace into remaining time.

use crate::monitor_trace as eprintln;
use super::cohort::{median, Profiles};
use super::schedule::{self, agent_name, effective_agents, extra_subagents, has_parallel_agents, makespan};
use super::{Action, MIN_SAMPLES};
use serde::Deserialize;
use std::collections::{BTreeMap, HashMap, HashSet};

/// Remaining time before correction by earlier forecasts.
#[derive(Debug)]
pub struct Timing {
    pub remaining: f64,
    pub unit_rate: f64,
    pub pace: f64,
    /// The current action already took longer than every measured one.
    pub tail: bool,
    pub lower: f64,
    pub upper: f64,
    /// Whole plan, known only from measured stages (controls `action_estimates` emission).
    pub total: Option<f64>,
    /// Parallel whole-plan makespan for non-staged adaptive plans.
    pub whole_makespan: Option<f64>,
    pub actions: Vec<ActionForecast>,
}

/// Forecast for one unfinished action.
#[derive(Debug)]
pub struct ActionForecast {
    pub action: Action,
    pub seconds: f64,
    pub measured: bool,
}

/// What has been observed of the running task.
#[derive(Clone, Debug, Default, Deserialize)]
pub struct Observed {
    /// Active seconds in the current action (single-agent fallback).
    pub step: f64,
    /// Active wall-clock seconds in the observed span, when it can be trusted.
    pub active: Option<f64>,
    /// Actions completed in that span.
    pub completed: i64,
    /// Active seconds spent in each agent's currently in-progress action.
    #[serde(default)]
    pub agent_steps: BTreeMap<String, f64>,
    /// Total agent-work seconds across active agents in the observed span, when tracked.
    #[serde(default)]
    pub work_active: Option<f64>,
}

impl Observed {
    /// Measure the single-agent work seconds spent on completed actions.
    ///
    /// Parameters: self - observation.
    /// Returns: work seconds, zero when unknown.
    pub fn finished_work_seconds(&self) -> f64 {
        let base = self.work_active.or(self.active);
        let in_flight = if self.agent_steps.is_empty() {
            self.step
        } else {
            sum(self.agent_steps.values().copied())
        };
        base.map_or(0.0, |active| (active - in_flight).max(0.0))
    }
}

/// Split values into quarters like Python's `quantiles(method='inclusive')`.
///
/// Parameters: values - at least one number.
/// Returns: the lower and upper quartiles.
pub fn quartiles(values: &[f64]) -> (f64, f64) {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let at = |quarter: usize| {
        let position = quarter * (sorted.len() - 1);
        let (index, part) = (position / 4, position % 4);
        let next = sorted[(index + 1).min(sorted.len() - 1)];
        (sorted[index] * (4 - part) as f64 + next * part as f64) / 4.0
    };
    (at(1), at(3))
}

/// Add numbers with the rounding correction that Python's `sum` uses.
///
/// Parameters: values - numbers to add.
/// Returns: the total.
pub fn sum(values: impl IntoIterator<Item = f64>) -> f64 {
    let (mut total, mut lost) = (0.0_f64, 0.0_f64);
    for value in values {
        let next = total + value;
        lost += if total.abs() >= value.abs() { (total - next) + value } else { (value - next) + total };
        total = next;
    }
    if lost.is_finite() { total + lost } else { total }
}

/// Find the largest value.
///
/// Parameters: values - numbers.
/// Returns: the maximum, or negative infinity for none.
fn largest(values: &[f64]) -> f64 {
    values.iter().copied().fold(f64::NEG_INFINITY, f64::max)
}

/// Identify which open actions are currently active (at most one per agent, falling back to index 0).
///
/// Parameters: open - open actions in plan order.
/// Returns: indices of active actions paired with whether each is the primary active slot.
fn active_open_indices(open: &[&Action]) -> HashMap<usize, bool> {
    eprintln!("open={}", open.len());
    let mut active = HashMap::new();
    let mut seen_agents: HashSet<&str> = HashSet::new();
    let mut first_assigned = false;
    for (index, action) in open.iter().enumerate() {
        if action.status == "in_progress" && seen_agents.insert(agent_name(action)) {
            active.insert(index, !first_assigned);
            first_assigned = true;
        }
    }
    if active.is_empty() && !open.is_empty() {
        active.insert(0, true);
    }
    eprintln!("active={}", active.len());
    active
}

/// Look up elapsed active seconds for one active action.
///
/// Parameters: action - active action; is_primary - whether it owns the scalar fallback; seen - observation.
/// Returns: elapsed active seconds on that action.
fn active_elapsed(action: &Action, is_primary: bool, seen: &Observed) -> f64 {
    seen.agent_steps
        .get(agent_name(action))
        .copied()
        .unwrap_or(if is_primary { seen.step } else { 0.0 })
        .max(0.0)
}

/// Combine measured pace with the time left in the current action (single sequential lane).
///
/// Parameters: rates - seconds per action; remaining - unfinished actions; seen - observed work.
/// Returns: typical remaining time and its historical spread.
pub fn adaptive(rates: &[f64], remaining: i64, seen: &Observed) -> Timing {
    eprintln!("rates={} remaining={remaining}", rates.len());
    let (unit_rate, spent, done) = (median(rates), seen.step, seen.completed as f64);
    let finished = seen.finished_work_seconds();
    // Two historical actions temper noisy early throughput.
    let mut pace = if seen.completed != 0 && finished > 0.0 {
        (2.0 * unit_rate + finished) / (2.0 + done) / unit_rate
    } else {
        1.0
    };
    let scale = |pace: f64| rates.iter().map(|rate| rate * pace).collect::<Vec<f64>>();
    let mut scaled = scale(pace);
    if spent >= largest(&scaled) {
        // The unfinished action costs at least this much, so it counts as
        // evidence instead of renewing a short remainder forever.
        let known = if seen.active.is_some() || seen.work_active.is_some() { done } else { 0.0 };
        let censored = (2.0 * unit_rate + finished + spent) / (3.0 + known);
        pace = pace.max(censored / unit_rate);
        scaled = scale(pace);
    }
    let rate = median(&scaled);
    // Live throughput alone has no historical spread.
    let (lower, upper) = if scaled.len() == 1 { (0.0, rate) } else { quartiles(&scaled) };
    let mut tail = false;
    let mut residual = rate - spent;
    let (low, high);
    if residual > 0.0 {
        (low, high) = ((lower - spent).max(0.0), residual.max(upper - spent));
    } else {
        let survivors: Vec<f64> = scaled.iter().filter(|value| **value > spent).map(|value| value - spent).collect();
        if survivors.len() >= MIN_SAMPLES {
            residual = median(&survivors);
            (low, high) = quartiles(&survivors);
        } else {
            // Too little evidence to promise a finish soon: assume another
            // typical action and show the uncertainty.
            residual = rate;
            (low, high) = (0.0, upper.max(spent));
            tail = true;
        }
    }
    let later = (remaining - 1) as f64;
    let result = Timing {
        remaining: residual + later * rate, unit_rate, pace, tail,
        lower: low + later * lower, upper: high + later * upper,
        total: None, whole_makespan: None, actions: Vec::new(),
    };
    eprintln!("remaining={}", result.remaining);
    result
}

/// Schedule point, lower and upper per-action durations across effective parallel lanes.
///
/// Parameters: open - open actions; point - typical durations; low - lower bounds;
///     high - upper bounds; actions - full plan actions; active_subagents - live runtime subagents.
/// Returns: `(remaining, lower, upper, extra_subagents)`.
fn schedule_bounds(
    open: &[&Action], point: &[f64], low: &[f64], high: &[f64], actions: &[Action], active_subagents: usize,
) -> (f64, f64, f64, usize) {
    eprintln!("open={} active_subagents={active_subagents}", open.len());
    let extra = extra_subagents(actions, active_subagents);
    let lanes = effective_agents(open, extra);
    let pair = |values: &[f64]| -> Vec<(&Action, f64)> { open.iter().copied().zip(values.iter().copied()).collect() };
    let remaining = makespan(&pair(point), &lanes);
    let lower = makespan(&pair(low), &lanes);
    let upper = remaining.max(makespan(&pair(high), &lanes));
    eprintln!("remaining={remaining} lower={lower} upper={upper}");
    (remaining, lower, upper, extra)
}

/// Forecast non-staged remaining time while respecting parallel subagent lanes and per-agent elapsed time.
///
/// Parameters: actions - plan actions; rates - seconds per action; seen - observed work;
///     active_subagents - live subagents reported by the runtime.
/// Returns: parallel makespan remaining time, spread and per-action forecasts.
pub fn adaptive_plan(actions: &[Action], rates: &[f64], seen: &Observed, active_subagents: usize) -> Timing {
    eprintln!("actions={} rates={} active_subagents={active_subagents}", actions.len(), rates.len());
    let open: Vec<&Action> = actions.iter().filter(|action| action.is_open()).collect();
    let in_progress_count = open.iter().filter(|action| action.status == "in_progress").count();
    let parallel = has_parallel_agents(actions, active_subagents) || in_progress_count > 1;
    if !parallel || open.is_empty() {
        let remaining_count = (open.len() as i64).max(1);
        let mut timing = adaptive(rates, remaining_count, seen);
        let rate = timing.unit_rate * timing.pace;
        let residual = timing.remaining - (remaining_count - 1) as f64 * rate;
        let primary = open.iter().position(|action| action.status == "in_progress").unwrap_or(0);
        timing.actions = open.iter().enumerate().map(|(index, action)| ActionForecast {
            action: (*action).clone(),
            seconds: if index == primary { residual } else { rate },
            measured: false,
        }).collect();
        eprintln!("remaining={}", timing.remaining);
        return timing;
    }
    let (unit_rate, finished) = (median(rates), seen.finished_work_seconds());
    let base_pace = if seen.completed != 0 && finished > 0.0 {
        (2.0 * unit_rate + finished) / (2.0 + seen.completed as f64) / unit_rate
    } else {
        1.0
    };
    let base_scaled: Vec<f64> = rates.iter().map(|rate| rate * base_pace).collect();
    let mut step_timings: HashMap<usize, Timing> = HashMap::new();
    let (mut overrun_pace, mut any_tail) = (1.0_f64, false);
    for (index, is_primary) in active_open_indices(&open) {
        let elapsed = active_elapsed(open[index], is_primary, seen);
        let single = adaptive(&base_scaled, 1, &Observed { step: elapsed, ..Observed::default() });
        overrun_pace = overrun_pace.max(single.pace);
        any_tail |= single.tail;
        step_timings.insert(index, single);
    }
    let pace = base_pace * overrun_pace;
    let scaled: Vec<f64> = rates.iter().map(|rate| rate * pace).collect();
    let pending_rate = median(&scaled);
    let (pending_low, pending_high) = if scaled.len() == 1 { (0.0, pending_rate) } else { quartiles(&scaled) };
    let (mut point, mut low, mut high, mut forecasts) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    for (index, action) in open.iter().enumerate() {
        let (sec, l, h) = step_timings.get(&index).map_or((pending_rate, pending_low, pending_high), |s| (s.remaining, s.lower, s.upper));
        point.push(sec);
        low.push(l);
        high.push(h);
        forecasts.push(ActionForecast { action: (*action).clone(), seconds: sec, measured: false });
    }
    let (remaining, lower, upper, extra) = schedule_bounds(&open, &point, &low, &high, actions, active_subagents);
    let all_refs: Vec<&Action> = actions.iter().collect();
    let all_items: Vec<(&Action, f64)> = all_refs.iter().map(|action| (*action, pending_rate)).collect();
    let whole_makespan = Some(makespan(&all_items, &effective_agents(&all_refs, extra)));
    let result = Timing {
        remaining, unit_rate, pace, tail: any_tail, lower, upper,
        total: None, whole_makespan, actions: forecasts,
    };
    eprintln!("remaining={}", result.remaining);
    result
}

/// Weight the remaining work by the measured cost of each kind of action across parallel lanes.
///
/// Parameters: actions - the plan's actions; profiles - measured kinds of work;
///     fallback - average action rates for other kinds; seen - observed work;
///     active_subagents - live subagents reported by the runtime.
/// Returns: remaining time with one forecast per action, or None without unfinished actions.
pub fn staged(
    actions: &[Action], profiles: &Profiles, fallback: &[f64], seen: &Observed, active_subagents: usize,
) -> Option<Timing> {
    eprintln!("actions={} active_subagents={active_subagents}", actions.len());
    let rates = |action: &Action| profiles.owners.get(&action.owner).map_or(fallback, Vec::as_slice);
    let measured = |action: &Action| profiles.owners.contains_key(&action.owner);
    let targets: Vec<(&Action, f64)> = actions.iter().map(|action| (action, median(rates(action)))).collect();
    let pending: Vec<&(&Action, f64)> = targets.iter().filter(|(action, _)| action.is_open()).collect();
    if pending.is_empty() {
        eprintln!("None");
        return None;
    }
    let complete: Vec<&(&Action, f64)> = targets.iter().filter(|(action, _)| action.status == "complete").collect();
    let span = &complete[complete.len().saturating_sub(seen.completed.max(0) as usize)..];
    let expected = if span.iter().all(|(action, _)| measured(action)) { sum(span.iter().map(|(_, target)| *target)) } else { 0.0 };
    let (finished, prior) = (seen.finished_work_seconds(), 2.0 * median(fallback));
    let pace = if expected != 0.0 && finished > 0.0 { (prior + finished) / (prior + expected) } else { 1.0 };
    let open_refs: Vec<&Action> = pending.iter().map(|(action, _)| *action).collect();
    let mut active_timings: HashMap<usize, Timing> = HashMap::new();
    let mut owner_overrun: HashMap<&str, f64> = HashMap::new();
    let mut any_tail = false;
    for (index, is_primary) in active_open_indices(&open_refs) {
        let action = open_refs[index];
        let scaled: Vec<f64> = rates(action).iter().map(|rate| rate * pace).collect();
        let current = adaptive(&scaled, 1, &Observed { step: active_elapsed(action, is_primary, seen), ..Observed::default() });
        any_tail |= current.tail;
        let entry = owner_overrun.entry(action.owner.as_str()).or_insert(1.0);
        *entry = entry.max(current.pace);
        active_timings.insert(index, current);
    }
    let (mut point, mut low, mut high, mut forecasts) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    for (index, (action, target)) in pending.iter().enumerate() {
        let (sec, l, h) = if let Some(current) = active_timings.get(&index) {
            (current.remaining, current.lower, current.upper)
        } else {
            let mult = pace * owner_overrun.get(action.owner.as_str()).copied().unwrap_or(1.0);
            let values: Vec<f64> = rates(action).iter().map(|value| value * mult).collect();
            let (q1, q3) = quartiles(&values);
            (target * mult, q1, if measured(action) { largest(&values) } else { q3 })
        };
        point.push(sec);
        low.push(l);
        high.push(h);
        forecasts.push(ActionForecast { action: (*action).clone(), seconds: sec, measured: measured(action) });
    }
    let (remaining, lower, upper, extra) = schedule_bounds(&open_refs, &point, &low, &high, actions, active_subagents);
    let all_refs: Vec<&Action> = targets.iter().map(|(action, _)| *action).collect();
    let all_items: Vec<(&Action, f64)> = targets.iter().map(|(action, target)| (*action, target * pace)).collect();
    let total = Some(if schedule::has_parallel_agents(actions, active_subagents) {
        makespan(&all_items, &effective_agents(&all_refs, extra))
    } else {
        sum(targets.iter().map(|(_, target)| *target)) * pace
    });
    let result = Timing {
        remaining, unit_rate: sum(pending.iter().map(|(_, target)| *target)) / pending.len() as f64,
        pace, tail: any_tail, lower, upper, total, whole_makespan: None, actions: forecasts,
    };
    eprintln!("remaining={}", result.remaining);
    Some(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::eprintln;

    /// The values match Python's statistics module and its built-in sum.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn statistics_match_python() {
        eprintln!("parameters=none");
        assert_eq!(quartiles(&[4.0, 1.0, 3.0, 2.0]), (1.75, 3.25));
        assert_eq!(quartiles(&[10.0, 20.0, 40.0]), (15.0, 30.0));
        assert_eq!(median(&[5.0, 1.0, 2.0, 4.0]), 3.0);
        assert_eq!(sum([0.1; 10]), 1.0);
        eprintln!("None");
    }

    /// An action that outlasts all history is renewed and marked as uncertain.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn overrun_marks_the_tail() {
        eprintln!("parameters=none");
        let timing = adaptive(
            &[60.0, 60.0, 60.0],
            1,
            &Observed { step: 600.0, active: Some(600.0), completed: 0, ..Observed::default() },
        );
        assert!(timing.tail);
        assert_eq!(timing.pace, 4.0);
        assert_eq!((timing.remaining, timing.upper), (240.0, 600.0));
        eprintln!("None");
    }
}
