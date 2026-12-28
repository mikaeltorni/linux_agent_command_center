//! Plan progress as the taskbar shows it: one label and the blocks of the bar.
pub(crate) mod timing;
use super::plan::{Step, PHASES};
use super::progress::Progress;
use serde_json::{json, Map, Value};
use std::collections::{HashMap, HashSet};

const INVESTIGATE: &str = "Investigate";
/// Label of a session whose plan does not exist yet.
pub const AWAITING: &str = "Investigate · Awaiting plan";
const WRITE_CODE: &str = "Write code";
const DOCUMENTATION: &str = "Write documentation";
/// Phase order of plans saved before the Investigate phase existed.
const LEGACY_ORDER: [&str; 4] = ["Establish worktree", "Plan", WRITE_CODE, DOCUMENTATION];
/// Phase order of plans with one worktree for all features.
const SETUP_ORDER: [&str; 5] = [INVESTIGATE, "Plan", "Establish worktree", WRITE_CODE, DOCUMENTATION];
/// Skipped actions named before the rest are only counted.
const SKIPPED_LIMIT: usize = 3;

/// Kind of a step in a feature cycle, in display order.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Role {
    Worktree,
    Tests,
    Code,
    Test,
    Debug,
    Commit,
}

const ROLES: [Role; 6] = [Role::Worktree, Role::Tests, Role::Code, Role::Test, Role::Debug, Role::Commit];

impl Role {
    /// Name a step by its place in the test, debug and commit loop.
    /// Parameters: number - part after `3.`; total - last number of the cycle.
    /// Returns: its role.
    fn of(number: u32, total: u32) -> Self {
        match number {
            0 => Role::Worktree,
            1 => Role::Tests,
            2 => Role::Code,
            // Plans saved before the testing step commit at 3.3.
            _ if number == total && (total == 3 || total % 3 == 1) => Role::Commit,
            _ => [Role::Debug, Role::Code, Role::Test][(number as usize - 1) % 3],
        }
    }

    /// Parameters: none.
    /// Returns: the action name in the plan label.
    fn action(self) -> &'static str {
        ["Establish worktree", "Write tests", WRITE_CODE, "Run tests", "Debug", "Commit"][self as usize]
    }

    /// Parameters: phase - Write code or Write documentation.
    /// Returns: the name below the bar.
    fn name(self, phase: &str) -> &'static str {
        if phase == WRITE_CODE {
            ["Worktree", "Tests", "Implementation", "Testing", "Debugging", "Commit"][self as usize]
        } else {
            ["Worktree", "Checks", "Writing", "Verification", "Corrections", "Commit"][self as usize]
        }
    }
}

/// Read the step number after `3.`.
/// Parameters: step - plan row.
/// Returns: the number, or None for a row outside a feature cycle.
fn cycle_number(step: &Step) -> Option<u32> {
    let digits = step.stage.strip_prefix("3.")?;
    let valid = digits == "0" || !digits.starts_with('0') && digits.bytes().all(|byte| byte.is_ascii_digit());
    if valid { digits.parse().ok() } else { None }
}

/// List the different features of some steps.
/// Parameters: steps - plan rows.
/// Returns: features in first-seen order.
fn features<'a>(steps: &[&'a Step]) -> Vec<&'a str> {
    let mut seen = HashSet::new();
    steps.iter().map(|step| step.feature.as_str()).filter(|feature| seen.insert(*feature)).collect()
}

/// Split steps into cycles, each starting again at a lower or equal number.
/// Parameters: steps - feature-cycle rows in plan order.
/// Returns: the cycles.
fn cycles<'a>(steps: &[&'a Step]) -> Vec<Vec<&'a Step>> {
    let mut result: Vec<Vec<&Step>> = Vec::new();
    for step in steps {
        match result.last_mut() {
            Some(cycle) if cycle.last().is_some_and(|last| cycle_number(step) > cycle_number(last)) => cycle.push(step),
            _ => result.push(vec![step]),
        }
    }
    result
}

/// Name every step of the feature cycles.
/// Parameters: steps - feature-cycle rows of all features.
/// Returns: roles by row number.
fn roles(steps: &[&Step]) -> HashMap<u64, Role> {
    eprintln!("steps=<workflow>");
    let mut result = HashMap::new();
    for feature in features(steps) {
        let own: Vec<&Step> = steps.iter().copied().filter(|step| step.feature == feature).collect();
        for cycle in cycles(&own) {
            let total = cycle.last().and_then(|step| cycle_number(step)).unwrap_or(0);
            result.extend(cycle.iter().map(|step| (step.number, Role::of(cycle_number(step).unwrap_or(0), total))));
        }
    }
    eprintln!("result=<workflow roles>");
    result
}

/// Combine the statuses of steps that share one block.
/// Parameters: phase - status of the outer phase; steps - rows of the block;
///     unreported - the phase only lacks its final report.
/// Returns: one status.
fn combined<'a>(phase: &'a str, steps: &[&Step], unreported: bool) -> &'a str {
    let mut enabled = steps.iter().filter(|step| step.status != "skipped").peekable();
    if phase == "skipped" && !unreported {
        "skipped"
    } else if steps.is_empty() {
        phase
    } else if enabled.peek().is_none() {
        "skipped"
    } else if enabled.clone().any(|step| step.status == "in_progress") {
        "in_progress"
    } else if enabled.all(|step| step.status == "complete") {
        "complete"
    } else if phase == "skipped" {
        "skipped"
    } else {
        "pending"
    }
}

/// Describe the steps of one phase.
/// Parameters: phase, status - outer phase; steps - its rows; unreported - it lacks a final report.
/// Returns: step IDs with their status, and the text below the bar.
fn describe(phase: &str, status: &str, steps: &[&Step], unreported: bool) -> (Map<String, Value>, String) {
    eprintln!("phase={phase} status={status} steps=<workflow> unreported={unreported}");
    let own: Vec<&Step> = steps.iter().copied().filter(|step| cycle_number(step).is_some()).collect();
    let general = match phase {
        INVESTIGATE => "Inspect code and logs; reproduce the issue",
        "Plan" => "Choose the change, scope and verification checks",
        "Establish worktree" => "Create an isolated task checkout",
        WRITE_CODE => "Write tests, code, test and commit each feature",
        _ => "Update, verify and commit the README",
    };
    if own.is_empty() || phase != WRITE_CODE && phase != DOCUMENTATION {
        eprintln!("(empty, {general})");
        return (Map::new(), general.into());
    }
    let roles = roles(&own);
    let single = features(&own).len() == 1 && cycles(&own).len() == 1;
    let groups: Vec<(String, Role, Vec<&Step>)> = if single {
        own.iter().map(|step| (step.stage.clone(), roles[&step.number], vec![*step])).collect()
    } else {
        let present: Vec<Role> = ROLES.into_iter().filter(|role| roles.values().any(|other| other == role)).collect();
        let first = usize::from(!present.contains(&Role::Worktree));
        present.into_iter().enumerate().map(|(index, role)| {
            let rows = own.iter().copied().filter(|step| roles[&step.number] == role).collect();
            (format!("3.{}", index + first), role, rows)
        }).collect()
    };
    let mut parts = Map::new();
    let mut names = Vec::new();
    for (index, (key, role, rows)) in groups.iter().enumerate() {
        let state = combined(status, rows, unreported);
        // A completed test run followed by a debug step found a failure.
        let failed = single && *role == Role::Test && state == "complete"
            && groups.get(index + 1).is_some_and(|next| next.1 == Role::Debug);
        let marker = match state {
            _ if failed => '✗',
            "complete" => '✓',
            "in_progress" => '▶',
            "skipped" => '⊘',
            _ => '○',
        };
        parts.insert(key.clone(), state.into());
        names.push(format!("{marker} {}", role.name(phase)));
    }
    let result = (parts, names.join(" · "));
    eprintln!("{result:?}");
    result
}

/// Pick the running step, or else the first pending one.
/// Parameters: steps - plan rows.
/// Returns: the step, or None when all are finished.
fn current<'a>(steps: &[&'a Step]) -> Option<&'a Step> {
    let with = |status: &str| steps.iter().copied().find(|step| step.status == status);
    with("in_progress").or_else(|| with("pending"))
}

impl Progress {
    /// Parameters: phase - outer phase.
    /// Returns: its rows in plan order.
    fn steps(&self, phase: &str) -> Vec<&Step> {
        self.tables.steps.iter().filter(|step| step.phase == phase).collect()
    }

    /// Parameters: none.
    /// Returns: the numbered code steps of all features.
    fn code_steps(&self) -> Vec<&Step> {
        let mut steps = self.steps(WRITE_CODE);
        steps.retain(|step| cycle_number(step).is_some());
        steps
    }

    /// Parameters: phase - outer phase.
    /// Returns: whether it only lacks its final report.
    fn is_unreported(&self, phase: &str) -> bool {
        self.unreported.iter().any(|other| other == phase)
    }

    /// Choose phase numbering for this plan.
    /// Parameters: self - measured progress.
    /// Returns: the display order of the plan's phases.
    fn order(&self) -> &'static [&'static str] {
        eprintln!("self=<workflow>");
        let has = |name: &str| self.tables.tasks.iter().any(|task| task.name == name);
        let result: &[&str] = match (has(INVESTIGATE), has("Establish worktree")) {
            (false, _) => &LEGACY_ORDER,
            (true, true) => &SETUP_ORDER,
            (true, false) => &PHASES,
        };
        eprintln!("{result:?}");
        result
    }

    /// Count one phase.
    /// Parameters: phase - outer phase.
    /// Returns: completed and enabled steps.
    fn phase_counts(&self, phase: &str) -> (usize, usize) {
        let steps = self.steps(phase);
        let count = |keep: fn(&str) -> bool| steps.iter().filter(|step| keep(&step.status)).count();
        (count(|status| status == "complete"), count(|status| status != "skipped"))
    }

    /// Count the whole plan. A phase without rows counts as one step.
    /// Parameters: none.
    /// Returns: completed and enabled steps.
    fn counts(&self) -> (usize, usize) {
        let mut result = (0, 0);
        for task in &self.tables.tasks {
            if task.status == "skipped" && !self.is_unreported(&task.name) {
                continue;
            }
            let (done, total) = if self.tables.steps.iter().any(|step| step.phase == task.name) {
                self.phase_counts(&task.name)
            } else {
                (usize::from(task.status == "complete"), usize::from(task.status != "skipped"))
            };
            result = (result.0 + done, result.1 + total);
        }
        result
    }

    /// Name the active phase.
    /// Parameters: none.
    /// Returns: the phase, how the turn ended, `Complete`, or empty text.
    fn stage(&self) -> &str {
        let tasks = &self.tables.tasks;
        let with = |status: &str| tasks.iter().find(|task| task.status == status);
        if !self.ended.is_empty() {
            &self.ended
        } else if self.awaiting_update && tasks.is_empty() {
            INVESTIGATE
        } else if let Some(task) = with("in_progress").or_else(|| with("pending")) {
            &task.name
        } else if with("complete").is_some() {
            "Complete"
        } else {
            ""
        }
    }

    /// Name the kind of turn.
    /// Parameters: none.
    /// Returns: its label.
    fn turn_label(&self) -> &'static str {
        match self.mode.as_str() {
            "question" if self.state == "complete" => "Question answered",
            "question" => "Question",
            "continue" => "Continuing",
            "steering" => "Updating plan",
            _ => "Task",
        }
    }

    /// Describe the plan and the turn that works on it.
    /// Parameters: none.
    /// Returns: the text above the bar.
    fn label(&self) -> String {
        let has_tasks = !self.tables.tasks.is_empty();
        if self.mode == "steering" {
            let task = Progress { mode: String::new(), ..self.clone() }.label();
            return if has_tasks && task != "Complete" { format!("Updating plan · {task}") } else { "Updating plan".into() };
        }
        if self.mode == "question" || self.task_pending {
            let prefix = if self.mode == "question" { self.turn_label() } else { "Task pending" };
            let task = Progress { mode: String::new(), state: String::new(), task_pending: false, ..self.clone() };
            return if has_tasks { format!("{prefix} · {}", task.label()) } else { prefix.into() };
        }
        if !self.ended.is_empty() {
            return self.ended.clone();
        }
        if self.awaiting_update && !has_tasks {
            return AWAITING.into();
        }
        self.action_label()
    }

    /// Describe the current numbered action with its counts.
    /// Parameters: none.
    /// Returns: the label of a plan in work.
    fn action_label(&self) -> String {
        let phase = self.stage();
        let (completed, total) = self.phase_counts(phase);
        let code = self.code_steps();
        let order = self.order();
        let numbered = !code.is_empty() || order != LEGACY_ORDER;
        let mut docs = self.steps(DOCUMENTATION);
        docs.sort_by_key(|step| cycle_number(step).is_none());
        let place = order.iter().position(|name| *name == phase);
        let mut label = match (current(&code), place) {
            (Some(step), Some(place)) if phase == WRITE_CODE => {
                let feature = features(&code).iter().position(|name| *name == step.feature).unwrap_or(0);
                let number = cycle_number(step).unwrap_or(0);
                format!("{}.{number} {}", place + 1 + feature, roles(&code)[&step.number].action())
            }
            (_, Some(place)) if numbered && phase == DOCUMENTATION => {
                let mut major = place + 1 + features(&code).len().saturating_sub(1);
                let mut minor = String::new();
                if let Some(step) = current(&docs) {
                    major += features(&docs).iter().position(|name| *name == step.feature).unwrap_or(0);
                    minor = cycle_number(step).map(|number| format!(".{number}")).unwrap_or_default();
                }
                format!("{major}{minor} {phase}")
            }
            (_, Some(place)) if numbered => format!("{} {phase}", place + 1),
            _ => phase.to_string(),
        };
        if let Some(step) = current(&docs).filter(|_| phase == DOCUMENTATION && docs.len() > 1) {
            label += &format!(" · {}", step.action);
        }
        if total > 0 {
            label += &format!("{}{completed} out of {total}", if numbered { " · " } else { " " });
        }
        if self.checkpoint_due {
            label += " · Plan update overdue";
        }
        label
    }

    /// Explain skipped work and missing reports.
    /// Parameters: none.
    /// Returns: up to two lines, or empty text.
    fn skipped_text(&self) -> String {
        let tasks = &self.tables.tasks;
        let mut names: Vec<String> = tasks.iter()
            .filter(|task| task.status == "skipped" && !self.is_unreported(&task.name))
            .map(|task| task.name.clone()).collect();
        let code = self.code_steps();
        let roles = roles(&code);
        let mut groups: Vec<(Option<Role>, &str, Vec<&Step>)> = Vec::new();
        for step in self.tables.steps.iter().filter(|step| step.status == "skipped") {
            if tasks.iter().rev().find(|task| task.name == step.phase).is_some_and(|task| task.status == "skipped") {
                continue;
            }
            let role = roles.get(&step.number).copied();
            let action = if role.is_some() { "" } else { step.action.as_str() };
            match groups.iter_mut().find(|group| group.0 == role && group.1 == action) {
                Some(group) => group.2.push(step),
                None => groups.push((role, action, vec![step])),
            }
        }
        let first = self.order().iter().position(|name| *name == WRITE_CODE).unwrap_or(0) + 1;
        for (role, action, steps) in groups.iter().take(SKIPPED_LIMIT) {
            let label = role.map_or(*action, |role| role.action());
            names.push(if steps.len() > 1 {
                format!("{label} ×{}", steps.len())
            } else if role.is_some() {
                let feature = features(&code).iter().position(|name| *name == steps[0].feature).unwrap_or(0);
                format!("{}.{} {label}", first + feature, cycle_number(steps[0]).unwrap_or(0))
            } else {
                label.to_string()
            });
        }
        let hidden: usize = groups.iter().skip(SKIPPED_LIMIT).map(|group| group.2.len()).sum();
        if hidden > 0 {
            names.push(format!("{hidden} more in plan"));
        }
        let mut lines = Vec::new();
        if !names.is_empty() {
            lines.push(format!("Skipped: {}", names.join(", ")));
        }
        if !self.unreported.is_empty() {
            lines.push(format!("Skipped (not reported): {} · {}", self.unreported.join(", "), self.skip_reason));
        }
        lines.join("\n")
    }

    /// Build the blocks of the bar: one per phase, or one per feature of a phase with several.
    /// Parameters: none.
    /// Returns: the blocks in plan order.
    fn segments(&self) -> Vec<Value> {
        let mut seen = HashSet::new();
        let mut result = Vec::new();
        for task in self.tables.tasks.iter().filter(|task| seen.insert(task.name.as_str())) {
            let phase = task.name.as_str();
            let steps = self.steps(phase);
            let unreported = self.is_unreported(phase);
            let numbered: Vec<&Step> = steps.iter().copied().filter(|step| cycle_number(step).is_some()).collect();
            let mut names = if phase == WRITE_CODE || phase == DOCUMENTATION { features(&numbered) } else { Vec::new() };
            // Closing rows outside a feature, such as the final README check, share one block.
            if phase == DOCUMENTATION && numbered.len() < steps.len() {
                names.push("-");
            }
            let mut block = |feature: &str, status: &str, steps: &[&Step]| {
                let (parts, description) = describe(phase, status, steps, unreported);
                let mut value = json!({
                    "phase": phase, "status": combined(status, steps, unreported), "label": phase, "description": description,
                });
                if !parts.is_empty() {
                    value["steps"] = parts.into();
                }
                if !feature.is_empty() && feature != "-" {
                    value["feature"] = feature.into();
                }
                result.push(value);
            };
            if names.len() < 2 {
                block("", &task.status, &steps);
                continue;
            }
            for name in names {
                let own: Vec<&Step> = steps.iter().copied().filter(|step| step.feature == name).collect();
                block(name, &task.status, &own);
            }
        }
        result
    }

    /// Build the plan part of a taskbar row.
    /// Parameters: none.
    /// Returns: label, counts and blocks; `available` is false without a plan.
    pub fn payload(&self) -> Value {
        let (completed, total) = self.counts();
        let available = total > 0 || !self.tables.tasks.is_empty();
        let mut result = if available {
            let phase = Some(self.phase_counts(self.stage())).filter(|counts| counts.1 > 0).unwrap_or((completed, total));
            let fraction = if total > 0 { json!(completed as f64 / total as f64) } else { json!(0) };
            json!({
                "label": self.label(), "available": true, "completed": completed, "total": total, "fraction": fraction,
                "segments": self.segments(), "phase_completed": phase.0, "phase_total": phase.1,
            })
        } else {
            let known = self.awaiting_update || !self.mode.is_empty();
            let status = if self.awaiting_update { "in_progress" } else { "pending" };
            json!({
                "label": if known { self.label() } else { "Awaiting plan".into() }, "available": false,
                "completed": 0, "total": 0, "fraction": 0, "phase_completed": 0, "phase_total": 0,
                "segments": [{"phase": INVESTIGATE, "status": status}],
            })
        };
        if !self.mode.is_empty() {
            let finished = |status: &str| matches!(status, "complete" | "skipped");
            result["interaction"] = json!({"mode": self.mode, "state": self.state, "label": self.turn_label()});
            result["task_complete"] = (available && self.tables.tasks.iter().all(|task| finished(&task.status))).into();
        }
        let skipped = if available { self.skipped_text() } else { String::new() };
        if !skipped.is_empty() {
            result["skipped_text"] = skipped.into();
        }
        result
    }
}
