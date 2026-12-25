//! Turns measured rates and the current pace into remaining time.

use super::cohort::{median, Profiles};
use super::{Action, MIN_SAMPLES};
use serde::Deserialize;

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
    /// Whole plan, known only from measured stages.
    pub total: Option<f64>,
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
#[derive(Clone, Copy, Debug, Deserialize)]
pub struct Observed {
    /// Active seconds in the current action.
    pub step: f64,
    /// Active seconds in the observed span, when it can be trusted.
    pub active: Option<f64>,
    /// Actions completed in that span.
    pub completed: i64,
}

impl Observed {
    /// Measure the time spent on completed actions.
    ///
    /// Parameters: self - observation.
    /// Returns: seconds, zero when unknown.
    fn finished_seconds(&self) -> f64 {
        self.active.map_or(0.0, |active| (active - self.step).max(0.0))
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

/// Combine measured pace with the time left in the current action.
///
/// Parameters: rates - seconds per action; remaining - unfinished actions; seen - observed work.
/// Returns: typical remaining time and its historical spread.
pub fn adaptive(rates: &[f64], remaining: i64, seen: Observed) -> Timing {
    let (unit_rate, spent, done) = (median(rates), seen.step, seen.completed as f64);
    let finished = seen.finished_seconds();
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
        let known = if seen.active.is_some() { done } else { 0.0 };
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
    Timing {
        remaining: residual + later * rate, unit_rate, pace, tail,
        lower: low + later * lower, upper: high + later * upper, total: None, actions: Vec::new(),
    }
}

/// Weight the remaining work by the measured cost of each kind of action.
///
/// Parameters: actions - the plan's actions; profiles - measured kinds of work;
///     fallback - average action rates for other kinds; seen - observed work.
/// Returns: remaining time with one forecast per action, or None without unfinished actions.
pub fn staged(actions: &[Action], profiles: &Profiles, fallback: &[f64], seen: Observed) -> Option<Timing> {
    let rates = |action: &Action| profiles.owners.get(&action.owner).map_or(fallback, Vec::as_slice);
    let measured = |action: &Action| profiles.owners.contains_key(&action.owner);
    let targets: Vec<(&Action, f64)> = actions.iter().map(|action| (action, median(rates(action)))).collect();
    let pending: Vec<&(&Action, f64)> = targets.iter().filter(|(action, _)| action.is_open()).collect();
    let first = pending.first()?.0;
    let complete: Vec<&(&Action, f64)> = targets.iter().filter(|(action, _)| action.status == "complete").collect();
    let span = &complete[complete.len().saturating_sub(seen.completed.max(0) as usize)..];
    // A fast action without a measured cost cannot prove that other work will
    // run faster.
    let expected = if span.iter().all(|(action, _)| measured(action)) {
        sum(span.iter().map(|(_, target)| *target))
    } else {
        0.0
    };
    let (finished, prior) = (seen.finished_seconds(), 2.0 * median(fallback));
    let pace = if expected != 0.0 && finished > 0.0 { (prior + finished) / (prior + expected) } else { 1.0 };
    let scaled: Vec<f64> = rates(first).iter().map(|rate| rate * pace).collect();
    let current = adaptive(&scaled, 1, Observed { step: seen.step, active: None, completed: 0 });
    let (mut lower, mut upper) = (current.lower, current.upper);
    let mut forecasts = vec![ActionForecast { action: first.clone(), seconds: current.remaining, measured: measured(first) }];
    for (action, target) in &pending[1..] {
        let multiplier = pace * if action.owner == first.owner { current.pace } else { 1.0 };
        let values: Vec<f64> = rates(action).iter().map(|value| value * multiplier).collect();
        let (low, high) = quartiles(&values);
        lower += low;
        upper += if measured(action) { largest(&values) } else { high };
        forecasts.push(ActionForecast { action: (*action).clone(), seconds: target * multiplier, measured: measured(action) });
    }
    let remaining = sum(forecasts.iter().map(|row| row.seconds));
    Some(Timing {
        remaining,
        unit_rate: sum(pending.iter().map(|(_, target)| *target)) / pending.len() as f64,
        pace,
        tail: current.tail,
        lower,
        upper: remaining.max(upper),
        total: Some(sum(targets.iter().map(|(_, target)| *target)) * pace),
        actions: forecasts,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The values match Python's statistics module and its built-in sum.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn statistics_match_python() {
        assert_eq!(quartiles(&[4.0, 1.0, 3.0, 2.0]), (1.75, 3.25));
        assert_eq!(quartiles(&[10.0, 20.0, 40.0]), (15.0, 30.0));
        assert_eq!(median(&[5.0, 1.0, 2.0, 4.0]), 3.0);
        assert_eq!(sum([0.1; 10]), 1.0);
    }

    /// An action that outlasts all history is renewed and marked as uncertain.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn overrun_marks_the_tail() {
        let timing = adaptive(&[60.0, 60.0, 60.0], 1, Observed { step: 600.0, active: Some(600.0), completed: 0 });
        assert!(timing.tail);
        assert_eq!(timing.pace, 4.0);
        assert_eq!((timing.remaining, timing.upper), (240.0, 600.0));
    }
}
