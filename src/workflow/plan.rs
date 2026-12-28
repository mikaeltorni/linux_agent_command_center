//! Parse the Tasks and Microsteps tables of a workflow plan.
use super::agent_plans;
use crate::pytext;
use std::collections::HashSet;
use std::fs;
use std::path::Path;

pub const SIZE_LIMIT: u64 = 64_000;
pub const PHASES: [&str; 4] = ["Investigate", "Plan", "Write code", "Write documentation"];
const LEGACY_PHASES: [&str; 4] = ["Establish worktree", "Plan", "Write code", "Write documentation"];
const SETUP_PHASES: [&str; 5] = ["Investigate", "Plan", "Establish worktree", "Write code", "Write documentation"];
const CYCLE_PHASES: [&str; 2] = ["Write code", "Write documentation"];
const STATUSES: [&str; 4] = ["pending", "in_progress", "complete", "skipped"];

/// One outer phase row.
#[derive(Clone, Debug, PartialEq)]
pub struct Task {
    pub name: String,
    pub status: String,
}

/// One concrete action.
#[derive(Clone, Debug, PartialEq)]
pub struct Step {
    pub number: u64,
    pub phase: String,
    pub action: String,
    pub status: String,
    pub evidence: String,
    pub feature: String,
    pub stage: String,
}

/// Both tables of a plan.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Tables {
    pub tasks: Vec<Task>,
    pub steps: Vec<Step>,
}

/// Tell whether work with this status is unfinished.
/// Parameters: status - accepted status.
/// Returns: true for pending and in_progress.
pub fn is_open(status: &str) -> bool {
    matches!(status, "pending" | "in_progress")
}

/// Parse a plan, ignoring rows that do not fit the format.
/// Parameters: content - Markdown text.
/// Returns: the accepted rows in file order.
pub fn parse(content: &str) -> Tables {
    let mut section = "";
    let mut tables = Tables::default();
    let mut seen = HashSet::new();
    for line in pytext::lines(content).map(pytext::strip) {
        if line.starts_with("## ") {
            section = line;
        } else if line.starts_with('|') && section == "## Tasks" {
            tables.tasks.extend(task(&cells(line)).filter(|_| tables.tasks.len() < SETUP_PHASES.len()));
        } else if line.starts_with('|') && section == "## Microsteps" {
            tables.steps.extend(step(&cells(line)).filter(|step| seen.insert(step.number)));
        }
    }
    eprintln!("plan::parse tasks={} steps={}", tables.tasks.len(), tables.steps.len());
    tables
}

/// Split a table row at pipes that are not escaped.
/// Parameters: row - trimmed table row.
/// Returns: the trimmed cells with escaped pipes restored.
fn cells(row: &str) -> Vec<String> {
    let row = row.trim_matches('|');
    let mut cells = Vec::new();
    let mut start = 0;
    for (index, _) in row.match_indices('|') {
        if !row[..index].ends_with('\\') {
            cells.push(&row[start..index]);
            start = index + 1;
        }
    }
    cells.push(&row[start..]);
    cells.into_iter().map(|cell| pytext::strip(cell).replace("\\|", "|")).collect()
}

/// Read one Tasks row.
/// Parameters: cells - row cells.
/// Returns: the phase, or None for a heading or malformed row.
fn task(cells: &[String]) -> Option<Task> {
    let [order, name, status, _] = cells else { return None };
    let numbered = !order.is_empty() && order.bytes().all(|byte| byte.is_ascii_digit());
    let name: String = name.chars().take(60).collect();
    (numbered && !name.is_empty() && STATUSES.contains(&status.as_str())).then(|| Task { name, status: status.clone() })
}

/// Read one Microsteps row in the five or seven column format.
/// Parameters: cells - row cells.
/// Returns: the action, or None for a heading or malformed row.
fn step(cells: &[String]) -> Option<Step> {
    let (number, phase, feature, stage, rest) = match cells {
        [number, phase, rest @ ..] if rest.len() == 3 => (number, phase, "", "", rest),
        [number, phase, feature, stage, rest @ ..] if rest.len() == 3 => (number, phase, feature.as_str(), stage.as_str(), rest),
        _ => return None,
    };
    let number: u64 = number.parse().ok()?;
    let numbered = CYCLE_PHASES.contains(&phase.as_str()) && !matches!(feature, "" | "-") && is_code_stage(stage);
    let short = cells.len() == 5;
    let valid_cycle = short || numbered || (phase != "Write code" && stage == "-");
    let [action, status, evidence] = rest else { return None };
    let accepted = number > 0
        && SETUP_PHASES.contains(&phase.as_str())
        && !action.is_empty()
        && STATUSES.contains(&status.as_str())
        && valid_cycle;
    accepted.then(|| Step {
        number,
        phase: phase.clone(),
        action: action.clone(),
        status: status.clone(),
        evidence: evidence.clone(),
        feature: if short || numbered { feature } else { "-" }.into(),
        stage: stage.into(),
    })
}

/// Recognize a numbered step of a feature cycle.
/// Parameters: stage - Stage cell.
/// Returns: true for 3.0, 3.1 and so on.
fn is_code_stage(stage: &str) -> bool {
    stage.strip_prefix("3.").is_some_and(|digits| {
        !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit()) && (digits == "0" || !digits.starts_with('0'))
    })
}

/// Read the feature cycles of a subagent's plan.
/// Parameters: path - subagent plan.
/// Returns: its numbered steps, empty when unreadable or oversized.
pub fn agent_steps(path: &Path) -> Vec<Step> {
    let small = fs::metadata(path).is_ok_and(|metadata| metadata.len() <= SIZE_LIMIT);
    let content = if small { fs::read_to_string(path).unwrap_or_default() } else { String::new() };
    let mut steps = parse(&content).steps;
    steps.retain(|step| CYCLE_PHASES.contains(&step.phase.as_str()) && is_code_stage(&step.stage));
    steps
}

/// Show each subagent's steps in place of the parent's rows for the same feature.
/// Parameters: plan - parent plan path; tables - its parsed rows, changed in place.
/// Returns: None.
pub fn merge_agents(plan: &Path, tables: &mut Tables) {
    eprintln!("plan=<path> tables=<workflow>");
    let delegated: Vec<Step> = agent_plans(plan).iter().flat_map(|path| agent_steps(path)).collect();
    if delegated.is_empty() {
        eprintln!("None");
        return;
    }
    tables.steps.retain(|step| !delegated.iter().any(|other| other.feature == step.feature));
    let first = tables.steps.iter().map(|step| step.number).max().unwrap_or(0) + 1;
    for task in &mut tables.tasks {
        if delegated.iter().any(|step| step.phase == task.name && step.status == "in_progress") {
            task.status = "in_progress".into();
        }
    }
    tables.steps.extend(delegated.into_iter().zip(first..).map(|(step, number)| Step { number, ..step }));
    eprintln!("None");
}

/// Correct phase rows the agent left behind its microsteps.
/// Parameters: tables - parsed rows, changed in place.
/// Returns: None; completed and skipped phases are never reopened.
pub fn reconcile(tables: &mut Tables) {
    let has = |name: &str| tables.tasks.iter().any(|task| task.name == name);
    let order: &[&str] = match (has("Investigate"), has("Establish worktree")) {
        (false, _) => &LEGACY_PHASES,
        (true, true) => &SETUP_PHASES,
        (true, false) => &PHASES,
    };
    let rank = |name: &str| order.iter().position(|phase| *phase == name);
    let steps: Vec<&Step> = tables.steps.iter().filter(|step| step.status != "skipped").collect();
    let mut later_started = false;
    for task in tables.tasks.iter_mut().rev() {
        let mut own = steps.iter().filter(|step| step.phase == task.name).peekable();
        let status = if !is_open(&task.status) {
            task.status.as_str()
        } else if own.peek().is_none() {
            if later_started { "complete" } else { task.status.as_str() }
        } else if own.clone().all(|step| step.status == "complete") {
            "complete"
        } else if task.status == "in_progress" || own.any(|step| step.status == "in_progress") {
            "in_progress"
        } else {
            "pending"
        };
        later_started |= steps.iter().any(|step| step.status != "pending" && rank(&step.phase) > rank(&task.name));
        task.status = status.to_string();
    }
}
