//! Removes what launchers and CLIs add to the prompts of a user.

use super::Turn;
use super::attachments::{compact, list_marker, number_native, paths, split_list};
use super::codex::is_context;
use crate::pytext::{is_space, strip};
use crate::vibe_hook::events::BOOT_CONTINUATION_PROMPT as CONTINUATION;
use regex::Regex;
use std::sync::LazyLock;

/// Workflow instructions, which Vibe stores as a separate block of the prompt.
static WORKFLOW: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"(?:\A|\n+)(?:Use the assigned workflow path|Write the workflow tables now at your assigned path)",
        r" `/[^`\n]+\.md`\. ",
        r"Start the selected workflow on (?:the first|every) task turn\. Selection is the invocation\. ",
        r"[^\n]*`ACC_WORKFLOW_FILE` at startup\.[^\n]*resume its first unfinished action\.",
        r"(?: During the turn, [^\n]*)?\z",
    ))
});
/// Wrapper that Cline puts around a prompt.
static CLINE: LazyLock<Regex> =
    LazyLock::new(|| compile(r#"(?s)\A<user_input mode="(?:act|plan)">(.*)</user_input>\z"#));
/// Instructions that earlier launchers wrote after a prompt.
static SKILL_SUFFIX: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"(?s)(?:\A|\n\n)Read the instructions: (?:[$/]general-programming-guidelines",
        r"|load general-programming-guidelines|# General Programming Guidelines\b.*?)",
        r" v\d+\.\d+(?:\.\d+)?(?: with the skill tool)? — they are mandatory for this task\.\z",
    ))
});
/// Instructions that earlier launchers wrote before a prompt.
static SKILL_PREFIX: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"\A(?:[$/]general-programming-guidelines|Load and follow the general-programming-guidelines ",
        r"skill with the skill tool before starting this task\.)\n\n",
    ))
});

/// Compile a pattern of the history readers.
///
/// Parameters: pattern - regular expression.
/// Returns: the pattern.
pub fn compile(pattern: &str) -> Regex {
    Regex::new(pattern).expect("valid pattern")
}

/// Reduce a recorded prompt to what the user wrote.
///
/// Parameters: text - recorded prompt; kind - session kind; images - number of recorded pictures.
/// Returns: the prompt with picture markers, or empty text for a generated prompt.
pub fn clean(text: &str, kind: &str, images: usize) -> String {
    let mut text = strip(text);
    if let Some(found) = CLINE.captures(text).filter(|_| kind == "cline") {
        text = strip(found.get(1).expect("prompt group").as_str());
    }
    let end = WORKFLOW.find(text).map_or(text.len(), |found| found.start());
    let (text, list) = split_list(text[..end].trim_end_matches(is_space));
    let end = SKILL_SUFFIX.find(text).map_or(text.len(), |found| found.start());
    let text = text[..end].trim_end_matches(is_space);
    let text = &text[SKILL_PREFIX.find(text).map_or(0, |found| found.end())..];
    let marked = if list.is_empty() {
        text.to_owned()
    } else {
        strip(&format!("{text} {}", list_marker(&list))).to_owned()
    };
    let result = number_native(compact(&marked, false), images);
    let reminder = kind == "grok" && result.starts_with("<system-reminder>") && result.ends_with("</system-reminder>");
    if result == CONTINUATION || is_context(strip(&result)) || reminder { String::new() } else { result }
}

/// Prepare a recorded prompt for display.
///
/// Parameters: turn - recorded prompt; kind - session kind.
/// Returns: the cleaned prompt with the sources of its pictures, or None for a generated prompt.
pub fn visible(turn: &Turn, kind: &str) -> Option<Turn> {
    // The text of OpenCode already numbers its pictures among all attached files.
    let count = if kind == "opencode" { 0 } else { turn.images.len() };
    let text = clean(&turn.text, kind, count);
    if text.is_empty() {
        return None;
    }
    let mut images: Vec<_> = turn.images.iter().filter(|source| !source.is_empty()).cloned().collect();
    if images.is_empty() {
        images = paths(&turn.text);
    }
    let (phase, at) = (turn.phase.clone(), turn.at.clone());
    Some(Turn { role: turn.role, text, images, phase, at, model: turn.model.clone(), effort: turn.effort.clone() })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Generated text is removed and the user's own stays.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn keeps_what_the_user_wrote() {
        let workflow = "Use the assigned workflow path `/a/b.md`. Start the selected workflow on every task turn. \
            Selection is the invocation. Read `ACC_WORKFLOW_FILE` at startup. Then resume its first unfinished action.";
        assert_eq!(clean(&format!("Fix it\n\n{workflow}"), "vibe", 0), "Fix it");
        assert_eq!(clean("<user_input mode=\"act\">Go\n</user_input>", "cline", 1), "Go 🖼 1");
        assert_eq!(clean("$general-programming-guidelines\n\nGo", "codex", 0), "Go");
        assert_eq!(clean(CONTINUATION, "claude", 0), "");
        assert_eq!(clean("<system-reminder>x</system-reminder>", "grok", 0), "");
        assert_eq!(clean("<system-reminder>x</system-reminder>", "claude", 0), "<system-reminder>x</system-reminder>");
    }
}
