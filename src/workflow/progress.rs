//! Measured progress of a workflow plan.
use super::checkpoint::{self, Completion};
use super::plan::{self, Tables, Task};
use super::{agent_plans, modified_ns, now_ns, plan_path};
use std::fs;
use std::path::Path;

pub const CHECKPOINT_INTERVAL_NS: i64 = 15 * 60 * 1_000_000_000;

/// Plan rows with the state of the turn that owns them.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Progress {
    pub tables: Tables,
    pub awaiting_update: bool,
    pub ended: String,
    pub unreported: Vec<String>,
    pub skip_reason: String,
    pub mode: String,
    pub state: String,
    pub task_pending: bool,
    pub checkpoint_due: bool,
}

/// Read a plan and its checkpoints.
/// Parameters: source - project directory or plan; relative paths give no progress.
/// Returns: the measured progress.
pub fn read(source: &Path) -> Progress {
    read_at(source, now_ns())
}

/// Read a plan and its checkpoints as seen at one moment.
/// Parameters: source - project directory or plan; now - nanoseconds since the epoch.
/// Returns: the measured progress; relative paths give none.
pub fn read_at(source: &Path, now: i64) -> Progress {
    let plan = plan_path(source);
    if !plan.is_absolute() {
        return Progress::default();
    }
    let request = checkpoint::read_request(&plan).unwrap_or_default();
    let progress = read_plan(&plan, request.plan_requested_at);
    let completion = checkpoint::read_completion(&plan).filter(|end| end.requested_at == request.requested_at);
    let ended = completion.is_some();
    let mode = request.mode.clone().unwrap_or_default();
    let state = if ended { "complete" } else { "active" }.to_string();
    let has_tasks = !progress.tables.tasks.is_empty();
    let open = progress.tables.tasks.iter().any(|task| plan::is_open(&task.status));
    let mut result = if mode == "question" && progress.awaiting_update && !ended {
        progress
    } else if mode == "question" {
        Progress { mode, state, ..progress }
    } else if open {
        let checkpoint_due = !ended && is_checkpoint_due(&plan, request.requested_at, now);
        Progress { mode, state, task_pending: ended, checkpoint_due, ..progress }
    } else {
        let result = completion.map_or(progress.clone(), |end| close(progress, end));
        if mode.is_empty() { result } else { Progress { mode, state, ..result } }
    };
    let unread = |plan: &Path| fs::metadata(plan).is_ok_and(|m| modified_ns(&m) <= request.requested_at.max(request.steering_receipt));
    if request.steering && has_tasks && !ended && unread(&plan) {
        result.mode = "steering".into();
        result.state = "active".into();
    }
    eprintln!("progress::read plan={} tasks={}", plan.display(), result.tables.tasks.len());
    result
}

/// Read the tables of the current plan.
/// Parameters: plan - plan path; requested_at - prompt the plan must answer, 0 for none.
/// Returns: reconciled rows, marked as awaiting an update when older than the prompt.
fn read_plan(plan: &Path, requested_at: i64) -> Progress {
    let asked = requested_at != 0;
    let missing = Progress { awaiting_update: asked, ..Progress::default() };
    let Ok(metadata) = fs::metadata(plan) else { return missing };
    let Some(content) = (metadata.len() <= plan::SIZE_LIMIT).then(|| fs::read_to_string(plan).ok()).flatten() else {
        return missing;
    };
    let mut tables = plan::parse(&content);
    if tables.tasks.is_empty() {
        return if asked { missing } else { Progress { tables, ..missing } };
    }
    plan::merge_agents(plan, &mut tables);
    plan::reconcile(&mut tables);
    Progress { tables, awaiting_update: asked && modified_ns(&metadata) <= requested_at, ..Progress::default() }
}

/// Mark everything unfinished as skipped once the turn has ended.
/// Parameters: progress - rows without open phases; end - turn end.
/// Returns: the closed progress.
fn close(mut progress: Progress, end: Completion) -> Progress {
    if progress.tables.tasks.is_empty() {
        let tasks = plan::PHASES.map(|name| Task { name: name.into(), status: "skipped".into() });
        return Progress {
            tables: Tables { tasks: tasks.into(), steps: Vec::new() },
            ended: end.outcome,
            unreported: plan::PHASES.map(String::from).into(),
            skip_reason: "Turn ended without an updated workflow plan".into(),
            ..Progress::default()
        };
    }
    for step in progress.tables.steps.iter_mut().filter(|step| plan::is_open(&step.status)) {
        step.status = "skipped".into();
    }
    let skip_reason = "Turn ended before these stages were reported complete".into();
    Progress { ended: end.outcome, skip_reason, ..progress }
}

/// Tell whether the agent has gone too long without updating its plan.
/// Parameters: plan - plan path; requested_at - prompt time; now - current time.
/// Returns: true when both the prompt and every plan file are 15 minutes old.
fn is_checkpoint_due(plan: &Path, requested_at: i64, now: i64) -> bool {
    if requested_at == 0 || now - requested_at < CHECKPOINT_INTERVAL_NS {
        return false;
    }
    let mut paths = agent_plans(plan);
    paths.push(plan.to_path_buf());
    let times: Option<Vec<i64>> = paths.iter().map(|path| fs::metadata(path).ok().map(|m| modified_ns(&m))).collect();
    times.and_then(|times| times.into_iter().max()).is_some_and(|updated| now - updated >= CHECKPOINT_INTERVAL_NS)
}
