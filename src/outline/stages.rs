//! Splits a plan into the stages of the workflow bar.

use crate::workflow::plan::{Step, Tables};
use crate::workflow::progress::Progress;

pub const WRITE_CODE: &str = "Write code";
pub const DOCUMENTATION: &str = "Write documentation";
const LEGACY_PHASES: &[&str] = &["Establish worktree", "Plan", WRITE_CODE, DOCUMENTATION];
const PHASES: &[&str] = &["Investigate", "Plan", WRITE_CODE, DOCUMENTATION];
const SETUP_PHASES: &[&str] = &["Investigate", "Plan", "Establish worktree", WRITE_CODE, DOCUMENTATION];

/// Work done by one numbered row such as 3.2.
#[derive(Clone, Copy, Debug, Eq, Hash, PartialEq)]
pub enum Role {
    Worktree,
    Tests,
    Code,
    Test,
    Debug,
    Commit,
}

const ROLES: [Role; 6] = [Role::Worktree, Role::Tests, Role::Code, Role::Test, Role::Debug, Role::Commit];

impl Role {
    /// Name the role in the panel title.
    ///
    /// Parameters: self - role.
    /// Returns: the name.
    pub fn title(self) -> &'static str {
        eprintln!("self={self:?}");
        let result = ["Establish worktree", "Write tests", "Write code", "Run tests", "Debug", "Commit"][self as usize];
        eprintln!("{result}");
        result
    }

    /// Name the role in the stage list.
    ///
    /// Parameters: self - role; phase - its phase.
    /// Returns: the name.
    fn label(self, phase: &str) -> &'static str {
        eprintln!("self={self:?} phase={phase}");
        let result = if phase == DOCUMENTATION {
            ["Worktree", "Checks", "Writing", "Verification", "Corrections", "Commit"][self as usize]
        } else {
            ["Worktree", "Tests", "Implementation", "Testing", "Debugging", "Commit"][self as usize]
        };
        eprintln!("{result}");
        result
    }
}

/// One block of the workflow bar.
#[derive(Clone, Debug, PartialEq)]
pub struct Stage {
    pub phase: String,
    pub feature: String,
    pub description: String,
    pub status: String,
    /// Status of each numbered row.
    pub parts: Vec<String>,
}

/// Choose the phase names of a plan's format.
///
/// Parameters: tables - plan.
/// Returns: the names in order, and whether this is the oldest format.
pub fn phase_order(tables: &Tables) -> (&'static [&'static str], bool) {
    eprintln!("tables=<workflow>");
    let has = |name: &str| tables.tasks.iter().any(|task| task.name == name);
    let result = match (has("Investigate"), has("Establish worktree")) {
        (false, _) => (LEGACY_PHASES, true),
        (true, true) => (SETUP_PHASES, false),
        (true, false) => (PHASES, false),
    };
    eprintln!("{result:?}");
    result
}

/// Read the number after `3.` of a numbered row.
///
/// Parameters: step - plan row.
/// Returns: the number, or nothing for a plain row.
pub fn stage_number(step: &Step) -> Option<u64> {
    let digits = step.stage.strip_prefix("3.")?;
    let plain = !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit());
    (plain && (digits == "0" || !digits.starts_with('0'))).then(|| digits.parse().ok()).flatten()
}

/// List the numbered rows of a phase.
///
/// Parameters: steps - plan rows; phase - phase name.
/// Returns: the rows in order.
pub fn numbered<'a>(steps: &[&'a Step], phase: &str) -> Vec<&'a Step> {
    steps.iter().copied().filter(|step| step.phase == phase && stage_number(step).is_some()).collect()
}

/// List values once, in first order.
///
/// Parameters: values - texts.
/// Returns: distinct texts.
pub fn distinct<'a>(values: impl IntoIterator<Item = &'a str>) -> Vec<&'a str> {
    let mut result = Vec::new();
    for value in values {
        if !result.contains(&value) {
            result.push(value);
        }
    }
    result
}

/// Split numbered rows where the numbers start again.
///
/// Parameters: rows - numbered rows.
/// Returns: the runs.
pub fn cycles<'a>(rows: &[&'a Step]) -> Vec<Vec<&'a Step>> {
    rows.chunk_by(|a, b| stage_number(a) < stage_number(b)).map(<[_]>::to_vec).collect()
}

/// Find the role of every numbered row.
///
/// Parameters: rows - numbered rows of one phase.
/// Returns: the roles in the order of the rows.
pub fn roles(rows: &[&Step]) -> Vec<Role> {
    eprintln!("rows=<workflow>");
    let mut result = vec![Role::Worktree; rows.len()];
    for feature in distinct(rows.iter().map(|row| row.feature.as_str())) {
        let places: Vec<usize> = (0..rows.len()).filter(|at| rows[*at].feature == feature).collect();
        for cycle in places.chunk_by(|a, b| stage_number(rows[*a]) < stage_number(rows[*b])) {
            let number = |at: &usize| stage_number(rows[*at]).unwrap_or(0);
            let total = cycle.last().map_or(0, number);
            for at in cycle {
                result[*at] = match number(at) {
                    0 => Role::Worktree,
                    1 => Role::Tests,
                    2 => Role::Code,
                    last if last == total && (total == 3 || total % 3 == 1) => Role::Commit,
                    other => [Role::Debug, Role::Code, Role::Test][((other - 1) % 3) as usize],
                };
            }
        }
    }
    eprintln!("{result:?}");
    result
}

/// Combine the state of a phase with that of its rows.
///
/// Parameters: phase - phase status; rows - its rows; unreported - the turn ended without a report.
/// Returns: the shown status.
fn status(phase: &str, rows: &[&Step], unreported: bool) -> String {
    if (phase == "skipped" && !unreported) || rows.is_empty() {
        return phase.to_string();
    }
    let mut enabled = rows.iter().map(|row| row.status.as_str()).filter(|status| *status != "skipped").peekable();
    let result = if enabled.peek().is_none() {
        "skipped"
    } else if rows.iter().any(|row| row.status == "in_progress") {
        "in_progress"
    } else if enabled.all(|status| status == "complete") {
        "complete"
    } else if phase == "skipped" {
        "skipped"
    } else {
        "pending"
    };
    result.to_string()
}

/// Describe the numbered rows of a phase.
///
/// Parameters: phase - name; state - phase status; rows - its rows; unreported - as for `status`.
/// Returns: the status of each part and the description.
fn parts(phase: &str, state: &str, rows: &[&Step], unreported: bool) -> (Vec<String>, String) {
    eprintln!("phase={phase} state={state} rows=<workflow> unreported={unreported}");
    let numbered = numbered(rows, phase);
    if phase != WRITE_CODE && numbered.is_empty() {
        let text = match phase {
            "Investigate" => "Inspect code and logs; reproduce the issue",
            "Plan" => "Choose the change, scope and verification checks",
            "Establish worktree" => "Create an isolated task checkout",
            _ => "Update, verify and commit the README",
        };
        eprintln!("([], {text})");
        return (Vec::new(), text.into());
    }
    let roles = roles(&numbered);
    let features = distinct(numbered.iter().map(|row| row.feature.as_str()));
    let single = features.len() == 1 && cycles(&numbered).len() == 1;
    let groups: Vec<(Role, String)> = if single {
        numbered.iter().zip(&roles).map(|(row, role)| (*role, status(state, &[row], unreported))).collect()
    } else {
        let present = ROLES.iter().filter(|role| roles.contains(role));
        present
            .map(|role| {
                let rows: Vec<&Step> = numbered.iter().zip(&roles).filter(|(_, own)| *own == role).map(|(row, _)| *row).collect();
                (*role, status(state, &rows, unreported))
            })
            .collect()
    };
    let names: Vec<String> = groups
        .iter()
        .enumerate()
        .map(|(at, (role, state))| {
            let repaired = single && *role == Role::Test && state == "complete";
            let failed = repaired && groups.get(at + 1).is_some_and(|(next, _)| *next == Role::Debug);
            format!("{} {}", if failed { "✗" } else { marker(state) }, role.label(phase))
        })
        .collect();
    let text = if names.is_empty() { "Write tests, code, test and commit each feature".into() } else { names.join(" · ") };
    let result = (groups.into_iter().map(|(_, state)| state).collect(), text);
    eprintln!("{result:?}");
    result
}

/// Choose the sign of a status.
///
/// Parameters: status - plan status.
/// Returns: the sign.
pub fn marker(status: &str) -> &'static str {
    match status {
        "complete" => "✓",
        "in_progress" => "▶",
        "skipped" => "⊘",
        _ => "○",
    }
}

/// Describe each phase of a plan.
///
/// Parameters: progress - plan state.
/// Returns: one stage per phase.
pub fn stages(progress: &Progress) -> Vec<Stage> {
    let tables = &progress.tables;
    let names = distinct(tables.tasks.iter().map(|task| task.name.as_str()));
    names.into_iter().map(|phase| stage(progress, phase, None)).collect()
}

/// Describe each block of the bar; phases with several features have one block for each.
///
/// Parameters: progress - plan state.
/// Returns: the blocks in order.
pub fn blocks(progress: &Progress) -> Vec<Stage> {
    let mut result = Vec::new();
    for phase in distinct(progress.tables.tasks.iter().map(|task| task.name.as_str())) {
        let rows: Vec<&Step> = progress.tables.steps.iter().filter(|step| step.phase == phase).collect();
        let mut features = if [WRITE_CODE, DOCUMENTATION].contains(&phase) {
            distinct(numbered(&rows, phase).iter().map(|row| row.feature.as_str()))
        } else {
            Vec::new()
        };
        if phase == DOCUMENTATION && rows.iter().any(|row| stage_number(row).is_none()) {
            features.push("-");
        }
        if features.len() < 2 {
            result.push(stage(progress, phase, None));
        } else {
            result.extend(features.into_iter().map(|feature| stage(progress, phase, Some(feature))));
        }
    }
    result
}

/// Describe one phase, or one feature in it.
///
/// Parameters: progress - plan state; phase - name; feature - feature key, `-` for plain rows.
/// Returns: the stage.
fn stage(progress: &Progress, phase: &str, feature: Option<&str>) -> Stage {
    let tables = &progress.tables;
    let own = |step: &&Step| step.phase == phase && feature.is_none_or(|feature| step.feature == feature);
    let rows: Vec<&Step> = tables.steps.iter().filter(own).collect();
    let mut states = tables.tasks.iter().filter(|task| task.name == phase).map(|task| task.status.as_str());
    let state = if feature.is_some() { states.next_back() } else { states.next() }.unwrap_or("pending");
    let unreported = progress.unreported.iter().any(|name| name == phase);
    let (parts, description) = parts(phase, state, &rows, unreported);
    let feature = feature.filter(|feature| *feature != "-").unwrap_or_default().to_string();
    Stage { phase: phase.into(), feature, description, status: status(state, &rows, unreported), parts }
}

/// Divide the bar between the blocks and their parts.
///
/// Parameters: blocks - stages; width - bar width in pixels.
/// Returns: left edge, right edge, stage and status of each piece.
pub fn spans(blocks: &[Stage], width: i32) -> Vec<(i32, i32, &Stage, &str)> {
    let count = blocks.len() as i32;
    if count == 0 || width <= 0 {
        return Vec::new();
    }
    let same = |pair: &[Stage]| pair[0].phase == pair[1].phase && pair[0].feature == pair[1].feature;
    let mut gaps: Vec<i32> = blocks.windows(2).map(|pair| if same(pair) { 2 } else { 7 }).collect();
    if width < count * 3 + gaps.iter().sum::<i32>() {
        gaps.fill(1);
    }
    if width < count + gaps.iter().sum::<i32>() {
        gaps.fill(0);
    }
    let usable = width - gaps.iter().sum::<i32>();
    let mut result = Vec::new();
    let (mut left, mut inset) = (0, 0);
    for (index, block) in blocks.iter().enumerate() {
        let right = usable * (index as i32 + 1) / count + inset;
        let (size, pieces) = (right - left, block.parts.len() as i32);
        if pieces > 1 && size >= pieces {
            let gap = ((size - pieces) / (pieces - 1)).min(2);
            let fill = size - gap * (pieces - 1);
            let mut start = left;
            for (at, status) in (1..).zip(&block.parts) {
                let end = if at == pieces { right } else { left + fill * at / pieces + gap * (at - 1) };
                result.push((start, end, block, status.as_str()));
                start = end + gap;
            }
        } else if size > 0 {
            result.push((left, right, block, block.status.as_str()));
        }
        if let Some(gap) = gaps.get(index) {
            inset += gap;
            left = right + gap;
        }
    }
    result
}
