//! Learns how long workflow actions take and estimates the time left.
//!
//! Only completed plans with trustworthy timing train the estimates.

pub mod accuracy;
mod cohort;
pub(crate) use cohort::median;
mod forecast;
mod observe;
mod publish;
mod history;
mod pace;
mod schedule;
mod store;
pub(crate) mod inputs;

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::Path;
use std::time::Duration;

/// Independent tasks needed before their timing is used.
const MIN_SAMPLES: usize = 3;

/// Default executing agent when an older caller omits agent ownership.
///
/// Parameters: none.
/// Returns: `"A1"`.
fn default_agent() -> String {
    "A1".into()
}

/// One counted action of a plan.
#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct Action {
    /// Row number, or none for a phase without rows.
    pub step: Option<i64>,
    /// Kind of work, such as `Write code/3.2`.
    pub owner: String,
    pub feature: String,
    pub status: String,
    /// Executing agent lane (`A1` for parent, `S1`/`S2`/... for subagents).
    #[serde(default = "default_agent")]
    pub agent: String,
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
    /// Feature and stage-role structure independent of merged step numbering.
    #[serde(default)]
    pub structural_layout: String,
    pub feature: Option<Feature>,
    /// All currently active features in plan order (supports concurrent subagents).
    #[serde(default)]
    pub active_features: Vec<Feature>,
    /// Live subagents reported by the runtime (e.g. footer count).
    #[serde(default)]
    pub active_subagents: usize,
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
    Publish(publish::Poll),
    Prepare(history::Candidate),
    Ingest(history::Evidence),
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
    let open = || store::Store::open(path, timeout);
    let result = match work {
        Work::Publish(poll) => publish::update(path, timeout, poll)?,
        Work::Estimate(tasks) => {
            let mut store = open()?;
            let results = tasks.iter().map(|task| publish::estimate(&mut store, task))
                .collect::<rusqlite::Result<Vec<Value>>>()?;
            json!(results)
        }
        Work::Record(sample) => json!(open()?.write(|db| store::record(db, &sample))?),
        Work::Prepare(candidate) => history::prepare(&open()?, candidate)?,
        Work::Ingest(evidence) => json!(open()?.write(|db| history::apply(db, evidence))?),
        Work::Unlabelled(kind) => json!(store::unlabelled(open()?.reader(), &kind)?),
        Work::LabelStages(kind, model, effort) =>
            json!(store::label_stages(open()?.reader(), &kind, &model, &effort)?),
    };
    eprintln!("result=<history response>");
    Ok(result)
}
