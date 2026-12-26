//! Tell a CLI's own screen furniture from typed text and agent output.

use super::patterns as p;
use crate::pytext::strip;

const CORNERS: &str = "╭╮╯╰┌┐┘└├┤╞╡";
const RULES: &str = "─━═╌╍╴╶";

/// Read the reasoning effort from Codex's model row.
///
/// Parameters: row - stripped row.
/// Returns: the effort as shown, or None for another row.
pub fn codex_effort(row: &str) -> Option<&str> {
    let status = p::CODEX_STATUS.iter().find_map(|pattern| pattern.captures(row))?;
    status.name("effort").map(|effort| effort.as_str())
}

/// Tell whether a row is a box border, with or without a label in it.
///
/// Grok writes its model into the bottom border of its text box, so a border
/// is a row that opens with a corner, closes with a corner or rule, and holds
/// a long rule.
///
/// Parameters: row - stripped row.
/// Returns: true for a border.
fn is_border(row: &str) -> bool {
    let mut characters = row.chars();
    let (Some(first), Some(last)) = (characters.next(), characters.next_back()) else {
        return false;
    };
    CORNERS.contains(first)
        && (CORNERS.contains(last) || RULES.contains(last))
        && p::BORDER_RULE.is_match(row)
}

/// Tell whether a row is a horizontal rule or a box border.
///
/// Parameters: row - stripped row.
/// Returns: true for a plain horizontal rule or box border.
pub fn is_rule_or_border(row: &str) -> bool {
    p::PLAIN_RULE.is_match(row) || is_border(row)
}

/// Tell whether a row is a status row with several `·` separators.
///
/// Parameters: row - stripped row.
/// Returns: true for a model or usage row.
pub fn is_dotted_status(row: &str) -> bool {
    row.matches('·').count() >= 2 && p::DOTTED_STATUS.is_match(row)
}

/// Tell whether a row is an explicit scroll-to-bottom indicator pill.
///
/// Parameters: row - stripped row.
/// Returns: true for a harness history scroll pill.
pub fn is_scroll_indicator(row: &str) -> bool {
    p::SCROLL_PILL.is_match(row)
}

/// Tell whether a row is scroll-control furniture around the text box.
///
/// Parameters: row - stripped row.
/// Returns: true for scroll pills, narrow down-arrow pills and scrolled shortcut footers.
pub fn is_scroll_chrome(row: &str) -> bool {
    is_scroll_indicator(row) || row == "↓" || p::SCROLLED_FOOTER.is_match(row)
}

/// Tell whether a row below the text box is status furniture.
///
/// Parameters: line - one row.
/// Returns: true for blank rows, borders, rules, scroll indicators and status rows.
pub fn is_chrome(line: &str) -> bool {
    let row = strip(line);
    row.is_empty()
        || p::CHROME.is_match(row)
        || is_scroll_chrome(row)
        || codex_effort(row).is_some()
        || is_rule_or_border(row)
        || is_dotted_status(row)
        || (row.matches('|').count() >= 2 && p::PIPED_STATUS.is_match(row))
        || (row.contains("Ctrl+") && row.contains('│'))
}

/// Tell whether a row is agent output.
///
/// Parameters: line - one row.
/// Returns: true for a known agent bullet or status prefix.
pub fn is_output(line: &str) -> bool {
    let row = strip(line);
    p::CHAT_BULLET.is_match(row) || p::NOTICE.is_match(row) || p::AGENT_STATUS.is_match(row)
}

/// Tell whether a row belongs to Codex's compact footer below its composer.
///
/// Parameters: line - one row.
/// Returns: true for the model row, its warning row or scrolled shortcut footer.
pub fn is_codex_footer(line: &str) -> bool {
    let row = strip(line);
    codex_effort(row).is_some() || row.starts_with('⚠') || p::SCROLLED_FOOTER.is_match(row)
}
