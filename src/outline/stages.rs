//! Splits a plan into the stages of the workflow bar.

use crate::workflow::plan::Step;
use crate::workflow::progress::Progress;

pub const WRITE_CODE: &str = "Write code";
pub const DOCUMENTATION: &str = "Write documentation";
pub use crate::workflow::plan::phase_order;
pub use crate::workflow::cycle::{cycles, distinct, numbered, roles, stage_number, Role, ROLES};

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
            let repaired = single && matches!(role, Role::Test | Role::Resolver) && state == "complete";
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

/// Keep individual failed attempts visible in the expanded panel.
/// Parameters: progress - plan state.
/// Returns: phase summaries, split by feature when a resolver cycle has retries.
pub fn stages(progress: &Progress) -> Vec<Stage> {
    eprintln!("progress=<workflow>");
    let tables = &progress.tables;
    let retries = tables.steps.iter().any(|row| {
        crate::workflow::cycle::resolver(row) && row.stage != "3.6"
    });
    let result = if retries {
        let mut result = blocks(progress);
        for (number, item) in (1..).zip(result.iter_mut()) {
            if !item.feature.is_empty() {
                item.description = format!("{number} · {}", item.description);
            }
        }
        result
    } else {
        let names = distinct(tables.tasks.iter().map(|task| task.name.as_str()));
        names.into_iter().map(|phase| stage(progress, phase, None)).collect()
    };
    eprintln!("result=<workflow stages>");
    result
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
