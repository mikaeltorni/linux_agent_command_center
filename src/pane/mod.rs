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

use crate::pytext::{split_lines, strip};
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
    /// Codex shows older output instead of the latest.
    history: bool,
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
        history: lines.iter().any(|line| strip(line) == "↓ Back to bottom · esc"),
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

    /// Antigravity mode placeholders and ruled subagent trays are not drafts.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn ignores_antigravity_mode_placeholders_and_subagent_tray() {
        let rule = "─".repeat(79);
        let placeholders = [
            "Accept-edits mode: file edits auto-approved (shift+tab to cycle)",
            "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)",
            "Plan mode: research & plan only (shift+tab to cycle)",
            "Best-of-N mode: parallel arms, /model to pick models (shift+tab to cycle)",
        ];
        let footers = [
            "? for shortcuts",
            "? for shortcuts                                accept-edits · Gemini Neon · high · 1 subagent(s)",
            "? for shortcuts                                accept-edits · Gemini Neon · max",
            "? for shortcuts                                auto · Gemini Neon · xhigh",
            "? for shortcuts                                plan · Gemini Neon · minimal",
            "? for shortcuts                                best-of-n · Gemini Neon · ultra",
            "? for shortcuts                                default · Gemini Neon",
        ];
        let tray = [
            "  ● Agent(self: ACC Qwen4 Default Maintainer) · Gemini Neon  Editing files · 5m44s",
            "  ○ Agent(research: Codebase Explorer) · Gemini Neon  Test environments risk le",
        ];
        for placeholder in placeholders {
            for footer in footers {
                let pane = format!(
                    "{rule}\n> {placeholder}\n{rule}\n{}\n{}\n{rule}\n{footer}\n",
                    tray[0], tray[1],
                );
                let parsed = facts(&pane);
                assert!(parsed.composer, "composer missing for {placeholder} / {footer}");
                assert_eq!(parsed.draft, "", "unexpected draft for {placeholder} / {footer}");
            }
        }
    }

    /// Real Antigravity drafts exclude subagent tray rows and keep extended placeholders.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn keeps_antigravity_typed_draft_separate_from_subagent_tray() {
        let rule = "─".repeat(79);
        let with_tray = format!(
            "{rule}\n> check the lockfile\n{rule}\n  ● Agent(self: Worker) · Gemini Neon  Editing files · 1m\n{rule}\n? for shortcuts                                accept-edits · Gemini Neon · max\n"
        );
        let parsed = facts(&with_tray);
        assert!(parsed.composer);
        assert_eq!(parsed.draft, "check the lockfile");

        let near_miss = format!(
            "{rule}\n> Accept-edits mode: file edits auto-approved (shift+tab to cycle) extra\n{rule}\n? for shortcuts                                accept-edits · Gemini Neon · max\n"
        );
        let extended = facts(&near_miss);
        assert!(extended.composer);
        assert_eq!(
            extended.draft,
            "Accept-edits mode: file edits auto-approved (shift+tab to cycle) extra"
        );
    }

    /// Unruled agent rows are not skipped and unknown rows below a rule do not cross into the composer.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn does_not_cross_composer_rule_or_skip_unruled_agent_rows() {
        let unruled = "Some output\n  ● Agent(self: Worker) · Gemini Neon  Done\n";
        let unruled_facts = facts(unruled);
        assert!(!unruled_facts.composer);
        assert_eq!(unruled_facts.draft, "");

        let rule = "─".repeat(79);
        let below_rule = format!(
            "{rule}\n> Accept-edits mode: file edits auto-approved (shift+tab to cycle)\n{rule}\n  Unknown status row below rule\n{rule}\n? for shortcuts\n"
        );
        let below_facts = facts(&below_rule);
        assert_eq!(below_facts.draft, "");
    }
}
