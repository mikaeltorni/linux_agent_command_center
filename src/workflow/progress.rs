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
    eprintln!("plan=<path> requested_at={requested_at}");
    let asked = requested_at != 0;
    let missing = Progress { awaiting_update: asked, ..Progress::default() };
    let Ok(metadata) = fs::metadata(plan) else {
        eprintln!("result=<missing>");
        return missing;
    };
    let Some(content) = (metadata.len() <= plan::SIZE_LIMIT).then(|| fs::read_to_string(plan).ok()).flatten() else {
        eprintln!("result=<unreadable>");
        return missing;
    };
    let mut tables = plan::parse(&content);
    if tables.tasks.is_empty() && tables.steps.is_empty() {
        let result = if asked { missing } else { Progress { tables, ..missing } };
        eprintln!("result=<empty>");
        return result;
    }
    plan::merge_agents_since(plan, &mut tables, requested_at);
    if tables.tasks.is_empty() {
        plan::synthesize_tasks(&mut tables);
    }
    plan::reconcile(&mut tables);
    let result = Progress { tables, awaiting_update: asked && modified_ns(&metadata) <= requested_at, ..Progress::default() };
    eprintln!("result=<tasks={}>", result.tables.tasks.len());
    result
}

/// Mark everything unfinished as skipped once the turn has ended.
/// Parameters: progress - rows without open phases; end - turn end.
/// Returns: the closed progress.
fn close(mut progress: Progress, end: Completion) -> Progress {
    eprintln!("progress=<workflow> end=<completion>");
    if progress.tables.tasks.is_empty() {
        let tasks = plan::PHASES.map(|name| Task { name: name.into(), status: "skipped".into() });
        let result = Progress {
            tables: Tables { tasks: tasks.into(), ..Tables::default() },
            ended: end.outcome,
            unreported: plan::PHASES.map(String::from).into(),
            skip_reason: "Turn ended without an updated workflow plan".into(),
            ..Progress::default()
        };
        eprintln!("result=<closed workflow>");
        return result;
    }
    for step in progress.tables.steps.iter_mut().filter(|step| plan::is_open(&step.status)) {
        step.status = "skipped".into();
    }
    let skip_reason = "Turn ended before these stages were reported complete".into();
    let result = Progress { ended: end.outcome, skip_reason, ..progress };
    eprintln!("result=<closed workflow>");
    result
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::outline::panel::Panel;

    /// Render the Kitty panel from a microsteps-only plan and its subagent plans.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn microsteps_only_plan_renders_panel_and_subagent_owners() {
        eprintln!("parameters=none");
        let dir = std::env::temp_dir().join(format!(
            "acc-progress-microsteps-{}-{}",
            std::process::id(),
            now_ns(),
        ));
        let agents = dir.join("plan.agents");
        fs::create_dir_all(&agents).unwrap();
        let plan = dir.join("plan.md");
        fs::write(
            &plan,
            "## Microsteps\n\
             | Step | Phase | Feature | Stage | Action | Status | Evidence |\n\
             | --- | --- | --- | --- | --- | --- | --- |\n\
             | 1 | Write code | codex/permissions | 3.0 | Create worktree | complete | ok |\n\
             | 2 | Write code | codex/permissions | 3.6 | Resolver | complete | merged |\n",
        )
        .unwrap();
        fs::write(
            agents.join("S1-cursor.md"),
            "## Microsteps\n\
             | Step | Phase | Feature | Stage | Action | Status | Evidence |\n\
             | --- | --- | --- | --- | --- | --- | --- |\n\
             | 1 | Write code | mt_stack/cursor | 3.0 | Create worktree | complete | wt |\n\
             | 2 | Write code | mt_stack/cursor | 3.2 | Implement | in_progress | editing |\n\
             | 3 | Write code | mt_stack/cursor | 3.6 | Resolver | skipped | parent |\n",
        )
        .unwrap();
        fs::write(
            plan.with_extension("request.json"),
            format!("{{\"requested_at_ns\": {}, \"plan_requested_at_ns\": {}, \"mode\": \"task\"}}", now_ns() - 10_000_000_000, now_ns() - 10_000_000_000),
        )
        .unwrap();

        let progress = read(&plan);
        let panel = Panel { progress, ..Panel::default() };
        assert!(!panel.awaits_plan());
        let caption = panel.text(false);
        assert!(!caption.contains("Awaiting plan"), "caption={caption}");
        assert!(caption.contains("Write code"), "caption={caption}");
        let owners = panel.owners(600);
        assert!(owners.iter().any(|(_, owner)| owner == "S1"), "owners={owners:?}");
        assert!(panel.bar(600, 0.0).len() > 2);

        let _ = fs::remove_dir_all(&dir);
        eprintln!("None");
    }
}
