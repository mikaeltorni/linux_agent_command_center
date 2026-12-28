//! Use the displayed workflow's phases and roles for historical timing.
use super::{current, roles, Progress, Role, Step, WRITE_CODE};
use crate::task_time::Action;
use crate::workflow::plan::{is_open, Tables, Task};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
pub struct Outline {
    scope: String,
    tasks: Vec<(String, String)>,
    steps: Vec<(u64, String, String, String, String)>,
    #[serde(default)]
    resolvers: Vec<u64>,
    ended: String,
    unreported: Vec<String>,
}

/// Rebuild the public workflow projection without private actions or evidence.
/// Parameters: outline - statuses and cycle metadata supplied by the workflow reader.
/// Returns: a progress object suitable for counts and stage selection.
fn progress(outline: Outline) -> Progress {
    eprintln!("outline=<workflow>");
    let tasks = outline
        .tasks
        .into_iter()
        .map(|(name, status)| Task { name, status })
        .collect();
    let steps = outline
        .steps
        .into_iter()
        .map(|(number, phase, status, feature, stage)| Step {
            owner: "A1".into(),
            number,
            phase,
            status,
            feature,
            stage,
            action: if outline.resolvers.contains(&number) { "Resolver".into() } else { String::new() },
            evidence: String::new(),
        })
        .collect();
    let result = Progress {
        tables: Tables { tasks, steps },
        ended: outline.ended,
        unreported: outline.unreported,
        ..Default::default()
    };
    eprintln!("result=<workflow>");
    result
}

/// Assign a stable history bucket to each enabled action, preserving legacy sample keys.
/// Parameters: plan - displayed phases; cycles - numbered code actions.
/// Returns: ordered owners and their statuses.
fn actions(plan: &Progress, cycles: &[&Step]) -> Vec<Action> {
    eprintln!("plan=<workflow> cycles=<steps>");
    let by_number = roles(cycles);
    let mut result = Vec::new();
    for task in &plan.tables.tasks {
        if task.status == "skipped" && !plan.is_unreported(&task.name) {
            continue;
        }
        let steps = plan.steps(&task.name);
        if steps.is_empty() && task.status != "skipped" {
            result.push(Action {
                step: None,
                owner: task.name.clone(),
                feature: String::new(),
                status: task.status.clone(),
            });
        }
        for step in steps.into_iter().filter(|s| s.status != "skipped") {
            let mut owner = task.name.clone();
            if let Some(role) = by_number.get(&step.number) {
                owner.push_str(match role {
                    Role::Worktree => "/worktree",
                    Role::Tests => "/3.1",
                    Role::Code => "/3.2",
                    Role::Test => "/test",
                    Role::Debug => "/debug",
                    Role::Docs => "/docs",
                    Role::Resolver => "/resolver",
                    Role::Commit => "/3.3",
                });
            }
            result.push(Action {
                step: Some(step.number as i64),
                owner,
                feature: step.feature.clone(),
                status: step.status.clone(),
            });
        }
    }
    eprintln!("result=<workflow actions>");
    result
}

/// Produce the timing contract consumed by observation and forecasting.
/// Parameters: outline - plan identity, phases and step statuses.
/// Returns: stable layout, counts, completion and remaining feature work.
pub fn facts(outline: Outline) -> Value {
    eprintln!("outline=<workflow>");
    let scope = outline.scope.clone();
    let plan = progress(outline);
    let (done, total) = plan.counts();
    let finished = total > 0
        && done == total
        && !plan.tables.tasks.is_empty()
        && plan
            .tables
            .tasks
            .iter()
            .all(|task| matches!(task.status.as_str(), "complete" | "skipped"));
    let cycles = plan.code_steps();
    let feature = current(&cycles)
        .filter(|_| plan.stage() == WRITE_CODE)
        .map(|step| {
            let remaining = cycles
                .iter()
                .filter(|s| s.feature == step.feature && is_open(&s.status))
                .count();
            json!({"name":step.feature,"remaining":remaining})
        });
    let actions = actions(&plan, &cycles);
    let layout = json!(actions
        .iter()
        .map(|a| (a.step, &a.owner, &a.feature))
        .collect::<Vec<_>>());
    let result = json!({"scope":scope,"done":done,"total":total,"finished":finished,
        "has_steps":!plan.tables.steps.is_empty(),"actions":actions,"feature":feature,
        "layout":crate::pyjson::dumps(&layout,None,true)});
    eprintln!("result=<plan facts>");
    result
}
