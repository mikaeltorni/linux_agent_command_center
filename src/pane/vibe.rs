//! Find Vibe's text box, which has no prompt glyph of its own on each row.

use super::patterns as p;
use crate::pytext::strip;

/// Approval modes that a narrow window shows instead of the full header.
const APPROVAL_MODES: [&str; 5] = ["accept edits", "auto approve", "smart approve", "ask", "custom"];

/// Rows of Vibe's text box.
#[derive(Clone, Copy, Debug)]
pub struct Region {
    /// First row of the header or suggestion menu.
    pub chrome: usize,
    /// First input row.
    pub start: usize,
    /// Row after the last input row.
    pub end: usize,
}

/// Locate Vibe's text box between its rules at the end of the screen.
///
/// Parameters: lines - screen rows.
/// Returns: its rows, or None for another CLI's screen.
pub fn locate<S: AsRef<str>>(lines: &[S]) -> Option<Region> {
    let line = |index: usize| lines[index].as_ref();
    let row = |index: usize| line(index).trim_end_matches(crate::pytext::is_space);
    let status = (0..lines.len()).rev().find(|&index| !strip(line(index)).is_empty())?;
    let end = status.checked_sub(1).filter(|&end| end >= 2)?;
    if !p::VIBE_BOTTOM.is_match(row(end)) {
        return None;
    }
    let mut start = end - 1;
    while start > 0 && (strip(line(start)).is_empty() || line(start).starts_with("  ")) {
        start -= 1;
    }
    let mut chrome = start.checked_sub(1)?;
    if !p::VIBE_INPUT.is_match(line(start)) {
        return None;
    }
    let header = row(chrome);
    let label = strip(header);
    let compact = header.starts_with(' ')
        && label.chars().count() >= 3
        && APPROVAL_MODES.iter().any(|mode| mode.starts_with(label));
    if !compact && !p::VIBE_HEADER.is_match(header) {
        return None;
    }
    // Suggestions for `/` and `@` sit directly above and change with each key.
    let first = line(start);
    let typed = first.strip_prefix("> ").unwrap_or(first).trim_start_matches(crate::pytext::is_space);
    if typed.starts_with(['/', '@']) && chrome > 0 && p::VIBE_MENU_BOTTOM.is_match(row(chrome - 1)) {
        let top = (0..chrome - 1).rev().find(|&index| !line(index).starts_with('│'));
        if let Some(top) = top.filter(|&top| p::VIBE_MENU_TOP.is_match(row(top))) {
            chrome = top;
        }
    }
    Some(Region { chrome, start, end })
}
