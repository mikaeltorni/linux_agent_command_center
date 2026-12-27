//! Learns how long workflow actions take and estimates the time left.
//!
//! Only completed plans with trustworthy timing train the estimates.

pub mod accuracy;
mod cohort;
mod forecast;
mod observe;
mod pace;
mod store;
pub(crate) mod inputs;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::Path;
use std::time::Duration;

/// Independent tasks needed before their timing is used.
const MIN_SAMPLES: usize = 3;

/// One counted action of a plan.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Action {
    /// Row number, or none for a phase without rows.
    pub step: Option<i64>,
    /// Kind of work, such as `Write code/3.2`.
    pub owner: String,
    pub feature: String,
    pub status: String,
}

impl Action {
    /// Tell whether the action still needs work.
    ///
    /// Parameters: self - action.
    /// Returns: true when pending or in progress.
    fn is_open(&self) -> bool {
        matches!(self.status.as_str(), "pending" | "in_progress")
    }
}

/// The feature being worked on.
#[derive(Debug, Deserialize)]
pub struct Feature {
    pub name: String,
    /// Its unfinished actions.
    pub remaining: i64,
}

/// The timing facts of one plan.
#[derive(Debug, Deserialize)]
pub struct Plan {
    /// Fingerprint of the planned work, without its progress.
    pub scope: String,
    pub done: i64,
    pub total: i64,
    pub finished: bool,
    /// Whether the plan lists its actions.
    pub has_steps: bool,
    pub actions: Vec<Action>,
    /// Text that changes when actions move, compared between observations.
    pub layout: String,
    pub feature: Option<Feature>,
}

/// What must match before one task predicts another.
#[derive(Clone, Debug, Deserialize)]
pub struct Labels {
    pub project: String,
    pub kind: String,
    pub model: String,
    /// Lower case and trimmed.
    pub effort: String,
}

/// A look at a running session.
#[derive(Debug, Deserialize)]
pub struct Sight {
    pub session: String,
    /// The agent's own conversation ID.
    pub sample: String,
    pub working: bool,
    pub now: f64,
    pub started: Option<f64>,
    /// Text that changes with the harness, model or effort.
    pub dimensions: String,
}

/// One plan to estimate, and to learn from when it is being watched.
#[derive(Debug, Deserialize)]
pub struct Task {
    pub plan: Plan,
    pub labels: Labels,
    pub sight: Option<Sight>,
    /// Known progress of a plan that is not watched.
    #[serde(default)]
    pub seen: Option<pace::Observed>,
}

/// One finished task.
#[derive(Debug, Deserialize)]
pub struct Completed {
    pub key: String,
    pub seconds: f64,
    pub units: i64,
    pub per_task: bool,
    pub labels: Labels,
}

/// Work on the timing history.
#[derive(Debug, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Work {
    /// Estimate plans and learn from the watched ones.
    Estimate(Vec<Task>),
    /// Add a finished task.
    Record(Completed),
    /// Read the effort of a finished task.
    Effort(String),
    /// Correct a finished task: key, model and effort.
    Relabel(String, String, String),
    /// List models of a harness whose actions lack an effort.
    Unlabelled(String),
    /// Add the effort to those actions: harness, model and effort.
    LabelStages(String, String, String),
}

/// Do one piece of work on the timing history.
///
/// Parameters: path - database file; timeout - longest wait for another writer; work - decoded request.
/// Returns: the reply value, or why the history could not be used.
pub fn run(path: &Path, timeout: Duration, work: Work) -> rusqlite::Result<Value> {
    eprintln!("path={path:?} timeout={timeout:?} work=<private history>");
    let mut store = store::Store::open(path, timeout)?;
    let result = match work {
        Work::Estimate(tasks) => {
            let results: rusqlite::Result<Vec<Value>> = tasks.iter().map(|task| match &task.sight {
                Some(sight) => store.write(|db| observe::observe(db, task, sight)),
                None => forecast::estimate(store.reader(), &task.plan, &task.labels, task.seen),
            }).collect();
            json!(results?)
        }
        Work::Record(sample) => json!(store.write(|db| store::record(db, &sample))?),
        Work::Effort(key) => json!(store::effort(store.reader(), &key)?),
        Work::Relabel(key, model, effort) => json!(store::relabel(store.reader(), &key, &model, &effort)?),
        Work::Unlabelled(kind) => json!(store::unlabelled(store.reader(), &kind)?),
        Work::LabelStages(kind, model, effort) =>
            json!(store::label_stages(store.reader(), &kind, &model, &effort)?),
    };
    eprintln!("result=<history response>");
    Ok(result)
}
