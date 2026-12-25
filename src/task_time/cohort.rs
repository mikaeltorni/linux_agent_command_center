//! Chooses which measured tasks may predict the current one.

use super::{Labels, MIN_SAMPLES};
use std::collections::{BTreeMap, HashSet};

/// Labels stored beside every measurement. Old rows may lack some.
#[derive(Clone, Debug, Default)]
pub struct Tags {
    pub project: Option<String>,
    pub kind: Option<String>,
    pub model: Option<String>,
    pub effort: Option<String>,
}

/// One completed task.
#[derive(Debug)]
pub struct Sample {
    pub tags: Tags,
    pub seconds: f64,
    pub units: f64,
    pub per_task: bool,
}

/// One completed action of a finished task.
#[derive(Debug)]
pub struct StageSample {
    pub tags: Tags,
    pub task: String,
    pub owner: String,
    pub seconds: f64,
}

/// Rates chosen for a forecast, and where they come from.
#[derive(Debug, Default)]
pub struct Rates {
    pub values: Vec<f64>,
    pub basis: String,
    pub history: String,
    pub samples: usize,
}

/// Measured action costs of finished tasks.
#[derive(Debug, Default)]
pub struct Profiles {
    /// One median for each task, for owners with enough tasks.
    pub owners: BTreeMap<String, Vec<f64>>,
    /// Independent tasks for each owner.
    pub counts: BTreeMap<String, usize>,
    /// One typical action for each task.
    pub tasks: Vec<f64>,
}

/// Find the middle value.
///
/// Parameters: values - at least one number.
/// Returns: the median, averaging the middle pair of an even count.
pub fn median(values: &[f64]) -> f64 {
    let mut sorted = values.to_vec();
    sorted.sort_by(f64::total_cmp);
    let middle = sorted.len() / 2;
    if sorted.len() % 2 == 1 { sorted[middle] } else { (sorted[middle - 1] + sorted[middle]) / 2.0 }
}

/// Choose the project's own measurements when there are enough, otherwise all that match.
///
/// A measurement with another model, harness or effort is never borrowed.
///
/// Parameters: rows - measurements; labels - current task; tags - reads a row's labels;
///     task - reads the identity that makes rows independent, or None when each row is.
/// Returns: the name of the chosen group and its rows.
pub fn matching<'a, T>(rows: Vec<&'a T>, labels: &Labels, tags: impl Fn(&T) -> &Tags,
                       task: Option<fn(&T) -> &str>) -> (String, Vec<&'a T>) {
    let same = |known: &Option<String>, wanted: &str| known.as_deref() == Some(wanted);
    let eligible: Vec<&T> = rows.into_iter().filter(|row| {
        let tags = tags(row);
        same(&tags.effort, &labels.effort)
            && (labels.model.is_empty() || same(&tags.model, &labels.model))
            && (labels.kind.is_empty() || same(&tags.kind, &labels.kind))
    }).collect();
    let local: Vec<&T> = eligible.iter().copied().filter(|row| same(&tags(row).project, &labels.project)).collect();
    let independent = match task {
        Some(task) => local.iter().map(|row| task(row)).collect::<HashSet<_>>().len(),
        None => local.len(),
    };
    let suffix = if labels.effort.is_empty() { "" } else { "/effort" };
    if independent >= MIN_SAMPLES {
        (format!("project/model{suffix}"), local)
    } else if !labels.model.is_empty() {
        (format!("model{suffix}"), eligible)
    } else {
        (if labels.kind.is_empty() { "all tasks" } else { "harness" }.into(), eligible)
    }
}

/// Prefer measured actions, then the totals of whole tasks.
///
/// Parameters: samples - completed tasks; total - actions in the plan; labels - current task.
/// Returns: seconds per action, or only a sample count when there are too few.
pub fn task_rates(samples: &[Sample], total: i64, labels: &Labels) -> Rates {
    let mut partial = 0;
    for per_task in [false, true] {
        let rows = samples.iter().filter(|row| row.per_task == per_task).collect();
        let (basis, cohort) = matching(rows, labels, |row: &Sample| &row.tags, None);
        partial = partial.max(cohort.len());
        if cohort.len() >= MIN_SAMPLES {
            return Rates {
                values: cohort.iter().map(|row| row.seconds / if per_task { total as f64 } else { row.units }).collect(),
                basis,
                history: if per_task { "task totals" } else { "microsteps" }.into(),
                samples: cohort.len(),
            };
        }
    }
    Rates { samples: partial, ..Rates::default() }
}

/// Group measured actions by the kind of work and by task.
///
/// Parameters: rows - verified actions; owners - kinds of work in the plan; labels - current task.
/// Returns: one vote per task for each kind of work.
pub fn stage_profiles(rows: &[StageSample], owners: &HashSet<&str>, labels: &Labels) -> Profiles {
    let mut result = Profiles::default();
    let mut by_task: BTreeMap<&str, Vec<f64>> = BTreeMap::new();
    for owner in owners {
        let rows = rows.iter().filter(|row| row.owner == *owner).collect();
        let (_, cohort) = matching(rows, labels, |row: &StageSample| &row.tags, Some(|row| &row.task));
        let mut tasks: BTreeMap<&str, Vec<f64>> = BTreeMap::new();
        for row in cohort {
            tasks.entry(&row.task).or_default().push(row.seconds);
        }
        if tasks.is_empty() {
            continue;
        }
        let votes: Vec<f64> = tasks.values().map(|values| median(values)).collect();
        for (task, vote) in tasks.keys().zip(&votes) {
            by_task.entry(task).or_default().push(*vote);
        }
        result.counts.insert(owner.to_string(), votes.len());
        if votes.len() >= MIN_SAMPLES {
            result.owners.insert(owner.to_string(), votes);
        }
    }
    result.tasks = by_task.values().map(|values| median(values)).collect();
    result
}
