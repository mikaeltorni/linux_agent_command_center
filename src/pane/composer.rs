//! Find the text box and the text typed into it.

use crate::pytext::split_lines;
use super::{chrome, patterns as p, vibe};
use crate::pytext::strip;

/// Hints that CLIs draw in an empty text box. A capture drops their dim style,
/// so only their exact text tells them from typing.
const PLACEHOLDERS: [&str; 19] = [
    // Antigravity.
    "accept-edits mode: file edits auto-approved (shift+tab to cycle)",
    "auto mode: edits & safe commands auto-approved (shift+tab to cycle)",
    "plan mode: research & plan only (shift+tab to cycle)",
    "best-of-n mode: parallel arms, /model to pick models (shift+tab to cycle)",
    "build anything",
    "how can i help?",
    "how can i help you today?",
    "ask anything",
    "send a message",
    // Codex, whose hints rotate.
    "ask codex to do anything",
    "explain this codebase",
    "summarize recent commits",
    "implement {feature}",
    "find and fix a bug in @filename",
    "write tests for @filename",
    "improve documentation in @filename",
    "run /review on my current changes",
    "use /skills to list available skills",
    // Claude Code with queued messages.
    "press up to edit queued messages",
];

/// Rows of the text box.
#[derive(Clone, Copy, Debug)]
pub enum Composer {
    /// Vibe's box between two rules.
    Vibe(vibe::Region),
    /// First and last row of a box that starts with a prompt glyph.
    Prompt(usize, usize),
}

/// Locate the text box.
///
/// Parameters: lines - screen rows.
/// Returns: its rows, or None when it is not visible.
pub fn locate(lines: &[&str]) -> Option<Composer> {
    vibe::locate(lines)
        .map(Composer::Vibe)
        .or_else(|| locate_prompt(lines).map(|(start, end)| Composer::Prompt(start, end)))
}

/// Locate a text box that starts with a prompt glyph.
///
/// Parameters: lines - screen rows.
/// Returns: its first and last row, or None.
fn locate_prompt(lines: &[&str]) -> Option<(usize, usize)> {
    let bottom = composer_bottom(lines)?;
    for index in (0..=bottom).rev() {
        let row = strip(lines[index]);
        if row.is_empty() || chrome::is_rule_or_border(row) {
            break;
        }
        if p::PROMPT.is_match(row) {
            let clean = lines[index + 1..=bottom].iter().all(|line| !chrome::is_output(line));
            return clean.then_some((index, bottom));
        }
        if chrome::is_output(row) {
            return None;
        }
    }
    // Newer Codex versions draw a model row and a warning row below a blank
    // row after the composer. Search only that short tail.
    let prompt = (bottom.saturating_sub(8)..=bottom)
        .rev()
        .find(|&index| {
            let row = strip(lines[index]);
            !row.is_empty() && !chrome::is_codex_footer(row)
        })
        .filter(|&index| p::PROMPT.is_match(strip(lines[index])))?;
    before_codex_footer(lines, prompt, bottom)
}

/// Find the last non-chrome row that can belong to a prompt composer.
///
/// Parameters: lines - screen rows.
/// Returns: the candidate bottom row index, or None when the screen is only chrome.
fn composer_bottom(lines: &[&str]) -> Option<usize> {
    let mut cursor = lines.len();
    while let Some(bottom) = (0..cursor).rev().find(|&index| !chrome::is_chrome(lines[index])) {
        if let Some(above_tray) = skip_antigravity_subagent_tray(lines, bottom) {
            cursor = above_tray;
            continue;
        }
        return Some(bottom);
    }
    None
}

/// Step above Antigravity's ruled subagent tray when `bottom` lands inside it.
///
/// Parameters: lines - screen rows; bottom - last non-chrome row.
/// Returns: the index of the rule directly above the tray, or None when not a ruled tray.
fn skip_antigravity_subagent_tray(lines: &[&str], bottom: usize) -> Option<usize> {
    if !p::ANTIGRAVITY_SUBAGENT.is_match(strip(lines[bottom])) {
        return None;
    }
    let mut top = bottom;
    while top > 0 && p::ANTIGRAVITY_SUBAGENT.is_match(strip(lines[top - 1])) {
        top -= 1;
    }
    (top > 0 && p::PLAIN_RULE.is_match(strip(lines[top - 1]))).then_some(top - 1)
}

/// Bound a composer that a blank row separates from Codex's footer.
///
/// Parameters: lines - screen rows; prompt - prompt row; bottom - last meaningful row.
/// Returns: the composer's first and last row, or None without such a footer.
fn before_codex_footer(lines: &[&str], prompt: usize, bottom: usize) -> Option<(usize, usize)> {
    (prompt + 1..=bottom)
        .filter(|&index| strip(lines[index]).is_empty())
        .find(|&separator| {
            let footer = || {
                lines[separator + 1..=bottom].iter().map(|line| strip(line)).filter(|row| !row.is_empty())
            };
            footer().any(|row| chrome::codex_effort(row).is_some()) && footer().all(chrome::is_codex_footer)
        })
        .map(|separator| (prompt, separator - 1))
}

/// Read the effort in Codex's status row below its composer.
///
/// Parameters: text - plain capture.
/// Returns: the lowercase effort, or empty text without such a row.
pub fn codex_effort(text: &str) -> String {
    let lines = split_lines(text);
    for index in (0..lines.len()).rev() {
        let row = strip(lines[index]);
        if let Some(effort) = chrome::codex_effort(row) {
            // Only furniture may separate the row from the composer.
            let below = locate_prompt(&lines).and_then(|(_, end)| lines.get(end + 1..index));
            return match below {
                Some(gap) if !gap.is_empty() && gap.iter().all(|line| chrome::is_chrome(line)) => {
                    effort.to_lowercase()
                }
                _ => String::new(),
            };
        }
        if !chrome::is_chrome(row) && !chrome::is_codex_footer(row) {
            break;
        }
    }
    String::new()
}

/// Read the typed text.
///
/// Parameters: lines - screen rows; composer - rows of the text box.
/// Returns: the text without its prompt glyph, or empty text when nothing is typed.
pub fn draft(lines: &[&str], composer: Option<Composer>) -> String {
    let (start, end) = match composer {
        None => return String::new(),
        Some(Composer::Vibe(region)) => return vibe_draft(lines, region),
        Some(Composer::Prompt(start, end)) => (start, end),
    };
    let mut parts = Vec::new();
    for line in &lines[start..=end] {
        let row = strip(line);
        if chrome::is_chrome(row) {
            continue;
        }
        let body = p::PROMPT.find(row).map_or(row, |glyph| &row[glyph.end()..]);
        let body = p::BOX_EDGE.replace(body, "");
        let body = body.trim_end_matches(crate::pytext::is_space);
        if !body.is_empty() {
            parts.push(body.to_owned());
        }
    }
    let text = parts.join("\n");
    let text = strip(&text);
    if is_placeholder(text) { String::new() } else { text.to_owned() }
}

/// Read the text typed into Vibe's text box.
///
/// Parameters: lines - screen rows; region - rows of the text box.
/// Returns: the typed text.
fn vibe_draft(lines: &[&str], region: vibe::Region) -> String {
    let first = lines[region.start];
    let first = match first.strip_prefix('>') {
        Some("") => "",
        Some(rest) => rest.strip_prefix(' ').unwrap_or(first),
        None => first,
    };
    let rest = lines[region.start + 1..region.end].iter().map(|line| line.strip_prefix("  ").unwrap_or(line));
    let text = std::iter::once(first).chain(rest).collect::<Vec<_>>().join("\n");
    strip(&text).to_owned()
}

/// Tell whether the text box holds only a CLI's hint.
///
/// Parameters: body - text without the prompt glyph.
/// Returns: true for a hint; text that merely starts like one is typed.
fn is_placeholder(body: &str) -> bool {
    let words: Vec<&str> =
        body.split(crate::pytext::is_space).filter(|word| !word.is_empty()).collect();
    let text = words.join(" ").to_lowercase();
    PLACEHOLDERS.contains(&text.as_str())
        || p::SUGGESTION.iter().any(|pattern| pattern.is_match(&text))
}

/// Replace the text box with a bare prompt, so typing does not look like agent work.
///
/// Parameters: text - plain capture; lines - its rows; composer - rows of the text box.
/// Returns: the reduced capture, or the capture itself without a text box.
pub fn residual(text: &str, lines: &[&str], composer: Option<Composer>) -> String {
    let (above, glyph, below) = match composer {
        None => return text.to_owned(),
        Some(Composer::Vibe(region)) => (&lines[..region.chrome], ">", &lines[..0]),
        Some(Composer::Prompt(start, end)) => {
            let glyph = lines[start..=end]
                .iter()
                .find_map(|line| p::PROMPT.captures(strip(line))?.get(1))
                .map_or(">", |glyph| glyph.as_str());
            (&lines[..start], glyph, &lines[end + 1..])
        }
    };
    [above, &[glyph], below].concat().join("\n")
}
