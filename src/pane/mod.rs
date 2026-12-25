//! Facts read from the captured terminal screen of an agent CLI.
//!
//! One capture is checked for a running turn, a finished turn, typed text, an
//! active goal and blocking banners. Nothing here logs screen text.

mod banner;
mod chrome;
mod composer;
mod footer;
mod ghost;
mod notice;
mod patterns;
mod question;
mod vibe;

pub use ghost::without_suggestion;

use crate::pytext::split_lines;
use serde::Serialize;

/// What one terminal capture shows.
#[derive(Debug, Serialize)]
pub struct Facts {
    /// A turn is running.
    in_progress: bool,
    /// Finish marker when it is the latest turn marker, or empty text.
    completed: String,
    /// Claude waits for agents it started.
    background: bool,
    /// Clock of Codex's running turn.
    elapsed: Option<u64>,
    /// Reasoning effort in Codex's status row, or empty text.
    effort: String,
    /// A `/goal` is active.
    goal: bool,
    /// Typed text in the text box, or empty text.
    draft: String,
    /// The text box is visible.
    composer: bool,
    /// The capture with the typed text removed.
    residual: String,
    /// Banner of an interrupted run.
    interrupted: Option<String>,
    /// Banner that stops a run.
    stopped: Option<String>,
    /// The latest banner reports a model at capacity.
    capacity: bool,
    /// Seconds until Codex retries by itself.
    resume: Option<u64>,
    /// Questions that wait for the user.
    questions: question::Questions,
    /// Latest error of the provider.
    error: Option<String>,
    /// Clock time at which Claude continues by itself.
    restart: Option<notice::Restart>,
}

/// Read every fact of one capture.
///
/// Parameters: text - plain terminal capture.
/// Returns: its facts.
pub fn facts(text: &str) -> Facts {
    let lines: Vec<&str> = split_lines(text)
        .into_iter()
        .map(|line| line.trim_end_matches(crate::pytext::is_space))
        .collect();
    let footer = footer::read(text);
    let composer = composer::locate(&lines);
    let banner = banner::candidate(text);
    Facts {
        in_progress: footer.in_progress,
        completed: footer.completed,
        background: footer.background,
        elapsed: footer.elapsed,
        effort: composer::codex_effort(text),
        goal: footer::active_goal(text),
        draft: composer::draft(&lines, composer),
        composer: composer.is_some(),
        residual: composer::residual(text, &lines, composer),
        interrupted: banner.and_then(banner::interrupted).map(str::to_owned),
        stopped: banner::stopped(text).map(str::to_owned),
        capacity: banner.is_some_and(banner::at_capacity),
        resume: banner::resume_seconds(text),
        questions: question::read(text),
        error: notice::provider_error(text).map(str::to_owned),
        restart: notice::restart(text),
    }
}

/// Add up a duration such as `1h 5m`.
///
/// Parameters: text - numbers with d, h, m or s units.
/// Returns: the seconds, or None when the text has no such part.
fn duration_seconds(text: &str) -> Option<u64> {
    let mut total = None;
    for part in patterns::DURATION_PART.captures_iter(text) {
        let scale = match &part[2] {
            "d" | "D" => 86_400,
            "h" | "H" => 3_600,
            "m" | "M" => 60,
            _ => 1,
        };
        let value = part[1].parse::<u64>().unwrap_or(u64::MAX).saturating_mul(scale);
        total = Some(value.saturating_add(total.unwrap_or(0)));
    }
    total
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A running Codex turn shows its clock and its effort, not a draft.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_a_running_codex_turn() {
        let facts = facts("• Working (1m 5s • esc to interrupt)\n\n› Explain this codebase\n");
        assert!(facts.in_progress && facts.composer);
        assert_eq!((facts.elapsed, facts.draft.as_str()), (Some(65), ""));
    }
}
