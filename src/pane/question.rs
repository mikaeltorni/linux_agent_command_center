//! Find questions on the screen that wait for the user's answer.

use super::patterns::{compile, CLAUDE_LIMIT_OPTION};
use crate::pytext::split_lines;
use crate::pytext::strip;
use regex::Regex;
use serde::Serialize;
use std::sync::LazyLock;

/// Vibe's row that says it waits.
static VIBE_INPUT: LazyLock<Regex> = LazyLock::new(|| {
    compile(r"^\s*[\u{2800}-\u{28ff}]+\s+User input required(?:…|\.\.\.)\s*\(", false, true)
});
/// Row that Vibe leaves behind once a question is answered.
static VIBE_ANSWERED: LazyLock<Regex> =
    LazyLock::new(|| compile(r"^[ \t]*(?:[\u{25be}\u{25b8}\u{25bc}]\s+)?Answered\b", false, true));
/// Vibe's question box.
static VIBE_BOX: LazyLock<Regex> = LazyLock::new(|| {
    compile(
        r"^\s*■\s+Asking \d+ questions?\b|^\s*│[^\n]*Enter (?:select|submit)[^\n]*Esc cancel",
        false,
        true,
    )
});
/// Codex's shortcut row below a question.
static CODEX: LazyLock<Regex> =
    LazyLock::new(|| compile(r"\benter to submit (?:answer|all)\b", true, false));
/// Claude's shortcut row below a question.
static CLAUDE: LazyLock<Regex> = LazyLock::new(|| {
    compile(r"\benter to (?:select|submit|confirm)\b.*\besc to cancel\b", true, false)
});
/// Selected option of Claude's permission dialog.
static CLAUDE_OPTION: LazyLock<Regex> = LazyLock::new(|| compile(r"^\s*❯\s*\d+\.\s", false, true));
/// The first option identifies a menu even after the selection moves.
static CLAUDE_FIRST_OPTION: LazyLock<Regex> =
    LazyLock::new(|| compile(r"^\s*❯?\s*1\.\s", false, false));
/// Shortcut that ends Claude's permission dialog.
static CLAUDE_CANCEL: LazyLock<Regex> =
    LazyLock::new(|| compile(r"\besc to cancel\b", true, false));
/// Status row of the other CLIs.
static WAITING: LazyLock<Regex> = LazyLock::new(|| {
    compile(
        r"^\s*[│┃◦•⠋ ]*\s*(?:waiting for (?:your answer|user input)|user input required)[.!… ]*$",
        true,
        true,
    )
});
/// Title of Antigravity's numbered question.
static ANTIGRAVITY: LazyLock<Regex> =
    LazyLock::new(|| compile(r"^\s*Question\s+\d+/\d+:", false, true));
/// Shortcut row of Antigravity's question.
static ANTIGRAVITY_KEYS: LazyLock<Regex> = LazyLock::new(|| {
    compile(
        r"Navigate\s*·\s*enter Select\s*·\s*esc Skip(?:\s*·\s*ctrl\+r Review)?\s*$",
        true,
        true,
    )
});

/// Which CLI's question controls one capture shows.
#[derive(Debug, Serialize)]
pub struct Questions {
    /// Antigravity's numbered question.
    antigravity: bool,
    /// Vibe's question box.
    vibe: bool,
    /// Codex's answer shortcut.
    codex: bool,
    /// Claude's question or permission dialog.
    claude: bool,
    /// A plain waiting row.
    other: bool,
}

/// Look for the question controls of every CLI.
///
/// Parameters: text - plain terminal capture.
/// Returns: the controls found.
pub fn read(text: &str) -> Questions {
    eprintln!("text=<redacted>");
    let rows: Vec<&str> =
        split_lines(text).into_iter().filter(|line| !strip(line).is_empty()).collect();
    let tail = last(&rows, 8).join("\n");
    // Only the last rows count, so a quoted dialog above the text box is ignored.
    let closing: Vec<&str> = last(&rows, 3).iter().map(|row| strip(row)).collect();
    let options = last(&rows, 12);
    let permission = CLAUDE_CANCEL.is_match(&closing.join(" "))
        && CLAUDE_OPTION.is_match(&options.join("\n"));
    // The quota picker uses the same keys as a question. Older menus can
    // remain above a real permission request, so check only the latest list.
    let claude = (CLAUDE.is_match(&tail) || permission)
        && !options.iter().rev()
            .find(|row| CLAUDE_FIRST_OPTION.is_match(row))
            .is_some_and(|row| CLAUDE_LIMIT_OPTION.is_match(row));
    let ended = split_lines(text.trim_end_matches(crate::pytext::is_space));
    // An answered question can stay above a newer status row in the same capture.
    let live = VIBE_ANSWERED.find_iter(text).last().map_or(text, |row| &text[row.end()..]);
    let result = Questions {
        antigravity: ANTIGRAVITY.is_match(text)
            && ANTIGRAVITY_KEYS.is_match(&last(&ended, 4).join("\n")),
        vibe: VIBE_INPUT.is_match(live) && VIBE_BOX.is_match(live),
        codex: CODEX.is_match(&tail),
        claude,
        other: WAITING.is_match(&tail),
    };
    eprintln!("result={result:?}");
    result
}

/// Take the last rows.
///
/// Parameters: rows - screen rows; count - most rows to take.
/// Returns: the final rows.
pub fn last<'a, 'b>(rows: &'b [&'a str], count: usize) -> &'b [&'a str] {
    &rows[rows.len().saturating_sub(count)..]
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A permission dialog counts only while it ends the screen.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_an_open_permission_dialog() {
        let dialog = " Proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel\n";
        assert!(read(dialog).claude);
        assert!(!read(&format!("{dialog}a\nb\nc\n")).claude);
        assert!(!read("").other);
    }

    /// An answered Vibe question does not count, but a newer one does.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn ignores_an_answered_question() {
        let open = " \u{2809} User input required… (2s)\n■ Asking 1 question\n";
        assert!(read(open).vibe);
        assert!(!read(&format!("{open}  Answered\n Working\n")).vibe);
        assert!(read(&format!("{open}  Answered\n{open}")).vibe);
    }
}
