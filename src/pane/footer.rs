//! Read the turn markers in the rows above the text box.

use crate::pytext::split_lines;
use super::{duration_seconds, patterns as p, vibe};
use crate::pytext::is_space;

/// Rows searched for a turn marker. Older rows can quote a spinner or a finish.
const TAIL_ROWS: usize = 15;

/// Turn state read from the footer.
#[derive(Debug, Default)]
pub struct Footer {
    pub in_progress: bool,
    pub completed: String,
    pub background: bool,
    pub elapsed: Option<u64>,
}

/// Read the turn state.
///
/// Parameters: text - plain capture.
/// Returns: the state shown by the latest marker.
pub fn read(text: &str) -> Footer {
    let rows = rows(text);
    let mut footer = Footer { elapsed: codex_elapsed(&rows), ..Footer::default() };
    for line in rows.iter().rev() {
        if p::BACKGROUND_WAIT.is_match(line) {
            footer.background = true;
            break;
        }
        if is_completed(line) || is_running(line) {
            break;
        }
    }
    if claude_busy(text) {
        footer.in_progress = true;
        return footer;
    }
    for line in rows.iter().rev() {
        if is_completed(line) {
            footer.completed = crate::pytext::strip(line).to_owned();
            break;
        }
        if is_running(line) {
            footer.in_progress = true;
            break;
        }
    }
    footer
}

/// Read the clock of a running Codex turn.
///
/// Parameters: rows - footer rows.
/// Returns: its seconds, or None when a finish is newer or no clock is shown.
fn codex_elapsed(rows: &[&str]) -> Option<u64> {
    rows.iter().rev().take_while(|line| !is_completed(line)).find_map(|line| {
        let running = p::TURN_RUNNING[0].captures(line.trim_end_matches(is_space))?;
        duration_seconds(&running["elapsed"])
    })
}

/// Select the footer rows.
///
/// Parameters: text - plain capture, blank padding included.
/// Returns: the last rows above Claude's agent list and Vibe's text box.
fn rows(text: &str) -> Vec<&str> {
    let mut rows = split_lines(text.trim_end_matches(is_space));
    for index in (0..rows.len()).rev() {
        if p::AGENT_LIST_MAIN.is_match(rows[index]) {
            rows.truncate(index);
            break;
        }
        if !p::AGENT_LIST_ROW.is_match(rows[index]) {
            break;
        }
    }
    if let Some(region) = vibe::locate(&rows) {
        rows.truncate(region.chrome);
    }
    rows.split_off(rows.len().saturating_sub(TAIL_ROWS))
}

/// Tell whether a row reports a finished turn.
///
/// Parameters: line - footer row.
/// Returns: true for a finish marker.
fn is_completed(line: &str) -> bool {
    p::TURN_COMPLETED.iter().any(|pattern| pattern.is_match(line))
}

/// Tell whether a row reports a running turn.
///
/// Parameters: line - footer row.
/// Returns: true for a spinner or interrupt hint.
fn is_running(line: &str) -> bool {
    let line = line.trim_end_matches(is_space);
    p::TURN_RUNNING.iter().any(|pattern| pattern.is_match(line))
}

/// Tell whether Claude's mode row offers the interrupt key.
///
/// Parameters: text - plain capture.
/// Returns: true while Claude works; quotes above or in the text box do not count.
fn claude_busy(text: &str) -> bool {
    let rules: Vec<_> = p::COMPOSER_RULE.find_iter(text).collect();
    let [.., above, below] = rules.as_slice() else {
        return false;
    };
    text[above.end()..below.start()].trim_start_matches(is_space).starts_with('❯')
        && p::BUSY_MODE.is_match(&text[below.end()..])
}

/// Tell whether a `/goal` is active.
///
/// Parameters: text - plain capture.
/// Returns: true when a status row shows the goal.
pub fn active_goal(text: &str) -> bool {
    p::GOAL_ROW.is_match(text)
        || p::COMPOSER_RULE
            .find_iter(text)
            .last()
            .is_some_and(|rule| p::GOAL_SHARED_ROW.find_at(text, rule.end()).is_some())
}
