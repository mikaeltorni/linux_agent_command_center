//! Find banners that report a blocked, interrupted or waiting run.

use crate::pytext::split_lines;
use super::{chrome, duration_seconds, patterns as p};
use crate::pytext::{is_space, strip};

/// Longer rows are prose that quotes a banner.
const MAX_BANNER_CHARACTERS: usize = 160;
/// Rows searched for Codex's retry countdown.
const RESUME_ROWS: usize = 32;

/// Tell whether a row can be a banner and not a quote of one.
///
/// Parameters: row - stripped row.
/// Returns: false for prose, log rows and agent messages.
fn can_be_banner(row: &str) -> bool {
    !row.is_empty()
        && row.chars().count() <= MAX_BANNER_CHARACTERS
        && !p::NUMBERED_ROW.is_match(row)
        && !p::CHAT_BULLET.is_match(row)
        && !p::NARRATION.is_match(row)
        && !row.contains("we should make it STOPPED")
        && !p::QUOTED_STALE.is_match(row)
        && row.matches('"').count() < 2
}

/// Find the last content row above the text box, the only place for a live banner.
///
/// Parameters: text - plain capture.
/// Returns: the stripped row, or None without content.
pub fn candidate(text: &str) -> Option<&str> {
    let mut below_prompt = true;
    for line in split_lines(text).into_iter().rev() {
        let row = strip(line);
        if row.is_empty()
            || p::BANNER_CHROME.is_match(row)
            || chrome::is_dotted_status(row)
            || chrome::is_scroll_chrome(row)
        {
            continue;
        }
        if p::BANNER_PROMPT.is_match(row) {
            if below_prompt {
                below_prompt = false;
                continue;
            }
            // An older prompt is history, not the live text box.
            return Some(row);
        }
        if !p::BANNER_NOTICE.is_match(row) {
            return Some(row);
        }
    }
    None
}

/// Keep a row that reports an interrupted run.
///
/// Parameters: row - row from `candidate`.
/// Returns: the row, or None for other content.
pub fn interrupted(row: &str) -> Option<&str> {
    (can_be_banner(row) && p::INTERRUPTED.iter().any(|pattern| pattern.is_match(row))).then_some(row)
}

/// Tell whether a row reports a model at capacity.
///
/// Parameters: row - row from `candidate`.
/// Returns: true for the capacity banner.
pub fn at_capacity(row: &str) -> bool {
    can_be_banner(row) && p::CAPACITY.is_match(row.trim_start_matches(['└', '■', ' ']))
}

/// Find the first row that reports a stopped run.
///
/// Parameters: text - plain capture.
/// Returns: the stripped row, or None.
pub fn stopped(text: &str) -> Option<&str> {
    split_lines(text)
        .into_iter()
        .map(strip)
        .find(|row| p::STOPPED.iter().any(|pattern| pattern.is_match(row)) && can_be_banner(row))
}

/// Read the time until Codex retries by itself.
///
/// Parameters: text - plain capture.
/// Returns: the seconds, or None without a live countdown.
pub fn resume_seconds(text: &str) -> Option<u64> {
    if !text.contains("Resuming in") {
        return None;
    }
    // Queued input can be taller than the tail, so drop its panels first.
    let rows = without_codex_panels(with_bare_composer(split_lines(text))).join("\n");
    let rows = split_lines(rows.trim_end_matches(is_space));
    let tail = &rows[rows.len().saturating_sub(RESUME_ROWS)..];
    // Codex can replace the quota banner with a tip below the live spinner.
    let body: Vec<&str> = tail
        .iter()
        .copied()
        .filter(|line| !line.trim_start_matches(is_space).starts_with("└ Tip:"))
        .collect();
    let body = body.join("\n");
    let countdown = p::RESUME.captures(candidate(&body)?)?;
    let live = countdown.name("spinner").is_some() && countdown.name("hint").is_some();
    if !live && !body.contains("Auto-continue is enabled") {
        return None;
    }
    duration_seconds(&countdown["duration"])
}

/// Reduce Codex's composer and the rows below it to a bare prompt.
///
/// Parameters: lines - screen rows.
/// Returns: the reduced rows, or all rows when newer output follows the composer.
fn with_bare_composer(mut lines: Vec<&str>) -> Vec<&str> {
    for index in (0..lines.len()).rev() {
        if p::CODEX_COMPOSER.is_match(lines[index]) {
            lines.truncate(index);
            lines.push("›");
            break;
        }
        if p::CODEX_TRANSCRIPT.is_match(lines[index]) {
            break;
        }
    }
    lines
}

/// Drop Codex's panels for queued input and approvals.
///
/// Parameters: lines - screen rows.
/// Returns: the rows without panel headers and their indented rows.
fn without_codex_panels(lines: Vec<&str>) -> Vec<&str> {
    let mut in_panel = false;
    lines
        .into_iter()
        .filter(|line| {
            if p::PANEL_HEADER.is_match(line) {
                in_panel = true;
            } else if !strip(line).is_empty() && !line.starts_with("  ") {
                in_panel = false;
            }
            !in_panel
        })
        .collect()
}
