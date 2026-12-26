//! Task categories of renamed windows: matching, the AI helper and the editor texts.

use crate::{process, pytext};
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::ErrorKind;
use std::process::Command;
use std::time::Duration;

/// Every category in hotkey order. The colors are in `agent_activity_age.py`.
const CATEGORIES: [&str; 10] = [
    "feature", "bugfix", "docs", "query", "config", "refactor", "test", "prompt", "other",
    "performance",
];
/// Alt+1 to Alt+9 pick the first categories; later ones have no key.
const HOTKEYS: usize = 9;
const HINT: &str = "No Alt+number: AI picks the category from the new title and this session's context";
const HELPER: &str = "kitty-terminal-description";
const HELPER_TIMEOUT: Duration = Duration::from_secs(20);
const PROMPTS: usize = 6;
const PROMPT_CHARS: usize = 400;
const CONTEXT_CHARS: usize = 4000;
/// Words that suggest a category when the helper gives no answer.
const KEYWORDS: [(&str, &[&str]); 7] = [
    ("bugfix", &["fix", "bug", "hotfix", "error", "crash", "regression", "broken"]),
    ("docs", &["doc", "docs", "readme", "changelog", "comment"]),
    ("test", &["test", "tests", "spec", "coverage"]),
    ("refactor", &["refactor", "cleanup", "clean up", "simplify", "dedupe"]),
    ("config", &["config", "setting", "settings", "install", "setup", "env"]),
    ("prompt", &["prompt", "instruction", "skill"]),
    (
        "performance",
        &[
            "performance", "perf", "speed", "latency", "throughput", "optimize", "optimise",
            "faster", "slow",
        ],
    ),
];
const QUESTIONS: [&str; 11] = [
    "what", "how", "why", "which", "when", "where", "explain", "describe", "can you", "could you",
    "is there",
];

/// One question about categories.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// The category that a title names itself.
    Title { name: String },
    /// The category of a title that names none, from the helper or its words.
    Pick { name: String, prompts: Vec<String> },
    /// The category of an Alt+number key.
    Hotkey { digit: usize },
    /// The two editor lines below the title.
    Editor { selected: String },
    /// The line shown after a rename.
    Notice { category: String, source: String, picked: String },
}

/// Answer one question.
///
/// Parameters: operation - decoded request.
/// Returns: the answer and the messages for the caller's log.
pub fn run(operation: &Operation) -> (Value, Vec<(&'static str, String)>) {
    let mut events = Vec::new();
    let result = match operation {
        Operation::Title { name } => json!(first_category(name, |c| c.is_ascii_alphanumeric())),
        Operation::Pick { name, prompts } => {
            let answer = ask_helper(name, prompts).unwrap_or_else(|error| {
                events.push(("warning", format!("classification helper failed: {error}")));
                ""
            });
            if answer.is_empty() { json!([guess(name), "fallback"]) } else { json!([answer, "ai"]) }
        }
        Operation::Hotkey { digit } => json!(match digit {
            1..=HOTKEYS => CATEGORIES[digit - 1],
            _ => "",
        }),
        Operation::Editor { selected } => json!(editor(selected)),
        Operation::Notice { category, source, picked } => json!(notice(category, source, picked)),
    };
    (result, events)
}

/// Find a word that is not part of a longer one.
///
/// Parameters: text - lowercase text; word - word to find; glued - characters that extend a word.
/// Returns: its first position, or None.
fn find_word(text: &str, word: &str, glued: fn(char) -> bool) -> Option<usize> {
    text.match_indices(word).map(|(start, _)| start).find(|&start| {
        !text[..start].ends_with(glued) && !text[start + word.len()..].starts_with(glued)
    })
}

/// Find the first category that a text names.
///
/// Parameters: text - any text; glued - characters that extend a word.
/// Returns: the category, or an empty text.
fn first_category(text: &str, glued: fn(char) -> bool) -> &'static str {
    let text = text.to_lowercase();
    CATEGORIES
        .iter()
        .filter_map(|name| find_word(&text, name, glued).map(|start| (start, *name)))
        .min()
        .map_or("", |(_, name)| name)
}

/// Tell whether a character belongs to a word, as `\w` does.
///
/// Parameters: character - character to test.
/// Returns: true for letters, digits and the underscore.
fn is_word(character: char) -> bool {
    character.is_alphanumeric() || character == '_'
}

/// Guess a category from the words of a title.
///
/// Parameters: name - window title.
/// Returns: a category, `other` when nothing matches.
fn guess(name: &str) -> &'static str {
    let text = name.to_lowercase();
    let present = |word: &&str| find_word(&text, word, |c| c.is_ascii_alphanumeric()).is_some();
    if let Some((category, _)) = KEYWORDS.iter().find(|(_, words)| words.iter().any(present)) {
        return category;
    }
    let asks = |start: &&str| text.strip_prefix(*start).is_some_and(|rest| !rest.starts_with(is_word));
    if pytext::strip(&text).ends_with('?') || QUESTIONS.iter().any(|start| asks(&start)) {
        "query"
    } else {
        "other"
    }
}

/// Read the category from a helper reply.
///
/// Parameters: reply - a category, `category|reason`, or text that names one.
/// Returns: the category, or an empty text.
fn parse_reply(reply: &str) -> &'static str {
    let first = pytext::split_lines(pytext::strip(reply)).first().copied().unwrap_or("");
    let head = first.split('|').next().unwrap_or("").to_lowercase();
    let head = pytext::strip(&head).trim_matches(['`', '"', '\'']);
    match CATEGORIES.iter().find(|name| **name == head) {
        Some(name) => name,
        None => first_category(reply, is_word),
    }
}

/// Write the helper request.
///
/// Parameters: name - window title; prompts - the session's prompts, oldest first.
/// Returns: the request object.
fn request(name: &str, prompts: &[String]) -> Value {
    let system = format!(
        "You classify software tasks for a desktop taskbar. The <new_title> is the \
         most important signal; the session context only disambiguates when the title \
         is unclear. Reply with exactly one category from this list: \
         {}. Optionally append '|<short reason>'. \
         Use query only for pure informational questions; a question mark alone does \
         not make a task query, and diagnosing broken or unexpected behavior is bugfix. \
         Do not answer or perform the task; only classify it.",
        CATEGORIES.join(", ")
    );
    let recent = &prompts[prompts.len().saturating_sub(PROMPTS)..];
    let blocks: Vec<String> = recent
        .iter()
        .map(|prompt| {
            let short: String = prompt.chars().take(PROMPT_CHARS).collect();
            format!("<prompt>\n{short}\n</prompt>")
        })
        .collect();
    let mut context: String = blocks.join("\n").chars().take(CONTEXT_CHARS).collect();
    if context.is_empty() {
        context.push_str("(no earlier prompts)");
    }
    let user = format!(
        "Classify the new window title below using the session's earlier prompts as context.\n\
         <new_title>\n{name}\n</new_title>\n<session_context>\n{context}\n</session_context>"
    );
    json!({"system_prompt": system, "user_prompt": user, "max_tokens": 24, "temperature": 0.0})
}

/// Ask the description helper for a category.
///
/// Parameters: name - window title; prompts - the session's prompts, oldest first.
/// Returns: the category, empty when the helper is off, missing or unclear, or why it failed.
fn ask_helper(name: &str, prompts: &[String]) -> std::io::Result<&'static str> {
    let enabled = std::env::var("ACC_USE_EXTERNAL_KITTY_DESCRIPTION").unwrap_or_default();
    if matches!(pytext::strip(&enabled).to_lowercase().as_str(), "0" | "false" | "no" | "off") {
        return Ok("");
    }
    let input = request(name, prompts).to_string();
    let mut command = Command::new(HELPER);
    let output = match process::reply_within(command.arg("generate-json"), &input, HELPER_TIMEOUT) {
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(""),
        output => output?,
    };
    let reply: Value = serde_json::from_slice(&output).unwrap_or_default();
    let text = reply["text"].as_str().filter(|_| reply["status"] == "ok");
    Ok(parse_reply(text.unwrap_or("")))
}

/// Name the key that picks a category.
///
/// Parameters: category - category name.
/// Returns: text such as `Alt+2`, or an empty text without a key.
fn hotkey(category: &str) -> String {
    let index = CATEGORIES[..HOTKEYS].iter().position(|name| *name == category);
    index.map_or(String::new(), |index| format!("Alt+{}", index + 1))
}

/// Write the category row and the hint below the title.
///
/// Parameters: selected - picked category, or empty.
/// Returns: two lines, with the picked category in brackets.
fn editor(selected: &str) -> String {
    let labels = CATEGORIES.map(|name| {
        let label = format!("{} {name}", hotkey(name));
        let label = label.trim_start();
        if name == selected { format!("[{label}]") } else { label.to_string() }
    });
    format!("{}\n{HINT}", labels.join("  "))
}

/// Tell which category a rename chose, and how.
///
/// Parameters: category - chosen category; source - manual, title, ai or fallback;
/// picked - category picked with a key.
/// Returns: one line.
fn notice(category: &str, source: &str, picked: &str) -> String {
    match source {
        _ if category.is_empty() => "Category: none".into(),
        "manual" if !picked.is_empty() => format!("Category: {category} ({})", hotkey(picked)),
        "title" => format!("Category: {category} (named in the new title)"),
        _ => format!("Category: {category} (AI picked from the new title and session context)"),
    }
}
