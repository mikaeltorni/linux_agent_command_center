//! Parse the Tasks and Microsteps tables of a workflow plan.
mod dotted;
mod models;
pub use models::AgentModel;
use super::agent_plans;
use crate::pytext;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::Path;

pub const SIZE_LIMIT: u64 = 1_048_576;
pub const PHASES: [&str; 4] = ["Investigate", "Plan", "Write code", "Write documentation"];
pub(crate) const LEGACY_PHASES: [&str; 4] = ["Establish worktree", "Plan", "Write code", "Write documentation"];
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
    pub owner: String,
    pub number: u64,
    pub phase: String,
    pub action: String,
    pub status: String,
    pub evidence: String,
    pub feature: String,
    pub stage: String,
}

/// Progress tables and optional model roster.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Tables {
    pub tasks: Vec<Task>,
    pub steps: Vec<Step>,
    pub models: HashMap<String, AgentModel>,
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
    eprintln!("content=<private plan>");
    let mut section = "";
    let mut tables = Tables::default();
    let mut rows = Vec::new();
    let (mut phases, mut actions) = (Vec::new(), Vec::new());
    for line in pytext::lines(content).map(pytext::strip) {
        if line.starts_with("## ") {
            section = line;
        } else if section == "## Agent models" {
            if let Some(model) = models::entry(line) {
                tables.models.insert(model.agent.clone(), model);
            }
        } else if line.starts_with('|') && section == "## Tasks" {
            let row = cells(line);
            if row.len() == 3 {
                phases.push(row);
            } else {
                tables.tasks.extend(task(&row).filter(|_| tables.tasks.len() < SETUP_PHASES.len()));
            }
        } else if line.starts_with('|') && section == "## Microsteps" {
            let row = cells(line);
            if row.len() == 3 {
                actions.push(row);
            } else {
                rows.push(row);
            }
        }
    }
    tables.steps = dotted::read(rows);
    if tables.tasks.is_empty() && tables.steps.is_empty() && !phases.is_empty() {
        let compact = compact(&phases, &actions);
        tables.tasks = compact.tasks;
        tables.steps = compact.steps;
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
    eprintln!("cells=<private>");
    let (number, phase, feature, stage, rest) = match cells {
        [number, phase, rest @ ..] if rest.len() == 3 => (number, phase, "", "", rest),
        [number, phase, feature, stage, rest @ ..] if rest.len() == 3 => (number, phase, feature.as_str(), stage.as_str(), rest),
        _ => { eprintln!("None"); return None },
    };
    let Ok(number) = number.parse::<u64>() else { eprintln!("None"); return None };
    let numbered = CYCLE_PHASES.contains(&phase.as_str()) && !matches!(feature, "" | "-") && is_code_stage(stage);
    let short = cells.len() == 5;
    let valid_cycle = short || numbered || (phase != "Write code" && stage == "-");
    let [action, status, evidence] = rest else { return None };
    let accepted = number > 0
        && SETUP_PHASES.contains(&phase.as_str())
        && !action.is_empty()
        && STATUSES.contains(&status.as_str())
        && valid_cycle;
    let result = accepted.then(|| Step {
        owner: "A1".into(),
        number,
        phase: phase.clone(),
        action: action.clone(),
        status: status.clone(),
        evidence: evidence.clone(),
        feature: if short || numbered { feature } else { "-" }.into(),
        stage: stage.into(),
    });
    eprintln!("result=<workflow step>");
    result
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
    eprintln!("path=<worker plan>");
    let result = agent_plan(path).steps;
    eprintln!("result=<worker steps>");
    result
}

/// Read a worker's numbered actions and roster from the same file snapshot.
/// Parameters: path - worker Markdown file.
/// Returns: filtered plan, empty for an unreadable or oversized file.
fn agent_plan(path: &Path) -> Tables {
    eprintln!("path=<worker plan>");
    let small = fs::metadata(path).is_ok_and(|metadata| metadata.len() <= SIZE_LIMIT);
    let content = if small { fs::read_to_string(path).unwrap_or_default() } else { String::new() };
    let mut result = parse(&content);
    result.steps.retain(|step| CYCLE_PHASES.contains(&step.phase.as_str()) && is_code_stage(&step.stage));
    eprintln!("result=<worker plan>");
    result
}

/// Show delegated steps until the parent takes over integration.
/// Parameters: plan - parent plan path; tables - its parsed rows, changed in place.
/// Returns: None.
pub fn merge_agents(plan: &Path, tables: &mut Tables) {
    eprintln!("plan=<path> tables=<workflow>");
    let since = super::checkpoint::read_request(plan).map_or(0, |request| request.plan_requested_at);
    merge_agents_since(plan, tables, since);
    eprintln!("None");
}

/// Merge only reports updated for this plan, before assigning worker IDs.
/// Parameters: plan - parent path; tables - parent rows to update; since - plan boundary in ns, zero for legacy plans.
/// Returns: None.
pub(super) fn merge_agents_since(plan: &Path, tables: &mut Tables, since: i64) {
    eprintln!("plan=<path> tables=<workflow> since={since}");
    let mut paths = agent_plans(plan);
    // Unfinished reports stay on disk across prompts so their writers can resume.
    if since > 0 {
        paths.retain(|path| fs::metadata(path).is_ok_and(|info| super::modified_ns(&info) >= since));
    }
    let mut delegated = Vec::new();
    for (path, owner) in paths.iter().zip(worker_names(&paths)) {
        let mut worker = agent_plan(path);
        if let Some(model) = worker.models.remove(&owner) {
            tables.models.insert(owner.clone(), model);
        }
        for step in &mut worker.steps {
            step.owner.clone_from(&owner);
        }
        delegated.extend(worker.steps);
    }
    if delegated.is_empty() {
        eprintln!("None");
        return;
    }
    // A worker skips integration. Keep that slot pending at the worker's
    // shifted stage number until the parent's own Resolver takes over.
    let mut positions = HashMap::new();
    let mut integrating = HashSet::new();
    for (index, step) in tables.steps.iter().enumerate() {
        if super::cycle::resolver(step) {
            positions.insert(step.feature.clone(), index);
            if step.status != "pending" {
                integrating.insert(step.feature.clone());
            }
        }
    }
    delegated.retain(|step| !integrating.contains(&step.feature));
    for step in &mut delegated {
        if positions.contains_key(&step.feature)
            && matches!(step.status.as_str(), "skipped" | "pending")
            && super::cycle::resolver(step)
        {
            step.status = "pending".into();
            step.owner = "A1".into();
        }
    }
    let order: HashMap<_, _> = tables.steps.iter().enumerate().map(|(i, s)| (s.number, i)).collect();
    tables.steps.retain(|step| !delegated.iter().any(|other| other.feature == step.feature));
    let first = tables.steps.iter().map(|step| step.number).max().unwrap_or(0) + 1;
    for task in &mut tables.tasks {
        if delegated.iter().any(|step| step.phase == task.name && step.status == "in_progress") {
            task.status = "in_progress".into();
        } else if task.status == "skipped" && delegated.iter().any(|step| step.phase == task.name && step.status == "complete") {
            // Let reconcile count the actual work, including any pending parent Resolver.
            task.status = "pending".into();
        }
    }
    tables.steps.extend(delegated.into_iter().zip(first..).map(|(step, number)| Step { number, ..step }));
    if !positions.is_empty() {
        tables.steps.sort_by_key(|s| positions.get(&s.feature).or_else(|| order.get(&s.number)).copied().unwrap_or(usize::MAX));
    }
    eprintln!("None");
}

/// Choose the phase names of a plan's format.
///
/// Parameters: tables - plan.
/// Returns: the names in order, and whether this is the oldest format.
pub fn phase_order(tables: &Tables) -> (&'static [&'static str], bool) {
    eprintln!("tables=<workflow>");
    let has = |name: &str| tables.tasks.iter().any(|task| task.name == name);
    let result: (&[&str], bool) = match (has("Investigate"), has("Establish worktree")) {
        (false, _) => (&LEGACY_PHASES, true),
        (true, true) => (&SETUP_PHASES, false),
        (true, false) if !has("Write documentation") => (&PHASES[..3], false),
        (true, false) => (&PHASES, false),
    };
    eprintln!("{result:?}");
    result
}

/// Derive canonical outer phase rows when a saved plan keeps microsteps without `## Tasks`.
/// Parameters: tables - parsed and subagent-merged workflow rows, updated in place.
/// Returns: None.
pub fn synthesize_tasks(tables: &mut Tables) {
    eprintln!("tables=<workflow steps={}>", tables.steps.len());
    if !tables.tasks.is_empty() || tables.steps.is_empty() {
        eprintln!("None");
        return;
    }
    let has = |phase: &str| tables.steps.iter().any(|step| step.phase == phase);
    let phases: &[&str] = if has("Establish worktree") {
        &SETUP_PHASES
    } else if has("Write documentation") {
        &PHASES
    } else {
        &PHASES[..3]
    };
    let last_present = phases.iter().rposition(|phase| has(phase)).unwrap_or(0);
    tables.tasks = phases
        .iter()
        .enumerate()
        .map(|(index, &name)| {
            let mut own = tables.steps.iter().filter(|step| step.phase == name).peekable();
            let status = if own.peek().is_some() {
                if own.all(|step| step.status == "skipped") { "skipped" } else { "pending" }
            } else if index < last_present {
                if name == "Write code" { "skipped" } else { "complete" }
            } else {
                "pending"
            };
            Task { name: name.into(), status: status.into() }
        })
        .collect();
    eprintln!("None");
}

/// Correct phase rows the agent left behind its microsteps.
/// Parameters: tables - parsed rows, changed in place.
/// Returns: None; completed and skipped phases are never reopened.
pub fn reconcile(tables: &mut Tables) {
    eprintln!("tables=<workflow>");
    let order = phase_order(tables).0;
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
    eprintln!("None");
}

/// Keep assigned numbers and fill gaps for older plans in filename order.
/// Parameters: paths - sorted worker files.
/// Returns: one safe display ID per file.
fn worker_names(paths: &[std::path::PathBuf]) -> Vec<String> {
    eprintln!("paths=<worker plans>");
    let mut used = HashSet::new();
    let assigned: Vec<_> = paths.iter().map(|path| {
        let stem = path.file_stem()?.to_str()?.split('-').next()?;
        let number = stem.strip_prefix('S')?.parse::<u32>().ok()?;
        (number > 0 && used.insert(number)).then_some(number)
    }).collect();
    let mut free = (1..).filter(|n| !used.contains(n));
    let result = assigned.into_iter().map(|id| {
        format!("S{}", id.unwrap_or_else(|| free.next().unwrap()))
    }).collect();
    eprintln!("{result:?}");
    result
}

/// Identify the agent on the active step, including phase-only parent plans.
/// Parameters: rows - steps in one displayed block.
/// Returns: the responsible agent label.
pub fn active_owner(rows: &[&Step]) -> String {
    eprintln!("rows=<workflow>");
    let result = rows.iter().find(|row| row.status == "in_progress")
        .map_or_else(|| "A1".into(), |row| row.owner.clone());
    eprintln!("{result}");
    result
}

/// Count distinct subagent owners currently working on an in-progress step.
///
/// Parameters: tables - merged workflow plan tables.
/// Returns: number of distinct non-parent owners with an in_progress step.
pub fn active_subagents(tables: &Tables) -> usize {
    eprintln!("tables=<workflow>");
    let result = models::active_workers(tables).len();
    eprintln!("result={result}");
    result
}

/// Read the compact tables written by Antigravity when the full template was cut off.
/// Parameters: phases - three-cell Tasks rows; actions - three-cell Microsteps rows.
/// Returns: outer phases and flat actions without invented feature or stage numbers.
fn compact(phases: &[Vec<String>], actions: &[Vec<String>]) -> Tables {
    eprintln!("phases=<private> actions=<private>");
    let mut tables = Tables::default();
    let header = |rows: &[Vec<String>], name: &str| {
        rows.first().is_some_and(|row| row == &[name, "Status", "Evidence"])
    };
    let status = |value: &str| if value == "done" { "complete".into() } else { value.to_owned() };
    if header(phases, "Task") {
        for row in phases.iter().skip(1) {
            let [name, state, detail] = row.as_slice() else { continue };
            let phase = match name.as_str() {
                "Execute" => "Write code",
                "Investigate" | "Plan" | "Write code" | "Write documentation" => name,
                _ => continue,
            };
            let index = tables.tasks.len();
            if PHASES.get(index) == Some(&phase) {
                tables.tasks.extend(task(&[index.to_string(), phase.into(), status(state), detail.clone()]));
            }
        }
    }
    // A compact list has no per-action phase. Only attach it after execution
    // starts so an early checklist cannot advance a pending phase.
    if header(actions, "Step") && tables.tasks.get(2).is_some_and(|task| {
        matches!(task.status.as_str(), "in_progress" | "complete")
    }) {
        for row in actions.iter().skip(1) {
            let [action, state, evidence] = row.as_slice() else { continue };
            let id = (tables.steps.len() + 1).to_string();
            tables.steps.extend(step(&[id, "Write code".into(), action.clone(), status(state), evidence.clone()]));
        }
    }
    eprintln!("result=<{} phases, {} actions>", tables.tasks.len(), tables.steps.len());
    tables
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Count distinct active subagent owners across merged plans and Resolver takeover.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn counts_distinct_active_subagents_in_merged_plan() {
        eprintln!("parameters=none");
        let dir = std::env::temp_dir().join(format!(
            "acc-plan-subagents-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        let agents = dir.join("plan.agents");
        fs::create_dir_all(&agents).unwrap();
        let plan = dir.join("plan.md");
        let parent_pending = "\
## Tasks
| Order | Task | Status | Details |
| --- | --- | --- | --- |
| 1 | Investigate | complete | done |
| 2 | Plan | complete | done |
| 3 | Write code | in_progress | delegating |

## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Investigate | - | - | Inspect | complete | ok |
| 2 | Write code | repo/a | 3.6 | Resolver for a | pending | - |
| 3 | Write code | repo/b | 3.6 | Resolver for b | pending | - |
";
        fs::write(&plan, parent_pending).unwrap();
        fs::write(
            agents.join("S1-a.md"),
            "\
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | repo/a | 3.1 | Tests | in_progress | - |
| 2 | Write code | repo/a | 3.2 | Code | in_progress | - |
| 3 | Write code | repo/a | 3.6 | Resolver | skipped | parent |
",
        )
        .unwrap();
        fs::write(
            agents.join("S2-b.md"),
            "\
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | repo/b | 3.2 | Code | in_progress | - |
| 2 | Write code | repo/b | 3.6 | Resolver | skipped | parent |
",
        )
        .unwrap();
        fs::write(
            agents.join("S3-c.md"),
            "\
## Microsteps
| Step | Phase | Feature | Stage | Action | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Write code | repo/c | 3.2 | Code | complete | ok |
| 2 | Write code | repo/c | 3.6 | Resolver | skipped | parent |
",
        )
        .unwrap();
        let mut tables = parse(parent_pending);
        merge_agents(&plan, &mut tables);
        assert_eq!(active_subagents(&tables), 2);

        // Parent A1 working on its own step is not counted as a subagent.
        tables.steps.push(Step {
            owner: "A1".into(),
            number: 99,
            phase: "Write code".into(),
            action: "Coordinate".into(),
            status: "in_progress".into(),
            evidence: "-".into(),
            feature: "repo/parent".into(),
            stage: "3.2".into(),
        });
        assert_eq!(active_subagents(&tables), 2);

        // Once parent Resolver takes over repo/a, S1 is dropped and only S2 remains active.
        let parent_resolving = parent_pending.replace(
            "| 2 | Write code | repo/a | 3.6 | Resolver for a | pending | - |",
            "| 2 | Write code | repo/a | 3.6 | Resolver for a | in_progress | - |",
        );
        fs::write(&plan, &parent_resolving).unwrap();
        let mut tables_after = parse(&parent_resolving);
        merge_agents(&plan, &mut tables_after);
        assert_eq!(active_subagents(&tables_after), 1);

        let _ = fs::remove_dir_all(&dir);
        eprintln!("None");
    }
}
