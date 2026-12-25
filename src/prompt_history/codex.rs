//! Reads the turns of a Codex session from its transcripts.

use super::content::{joined, number_time, plain, source, text, text_time};
use crate::pytext::strip;
use crate::worktree::extract;
use crate::worktree::records::each_line;
use regex::{Captures, Regex, bytes};
use serde::Serialize;
use serde_json::{Value, json};
use std::path::PathBuf;
use std::sync::LazyLock;

/// Compile a pattern of this file.
///
/// Parameters: pattern - regular expression.
/// Returns: the pattern.
fn compile(pattern: &str) -> Regex {
    Regex::new(pattern).expect("valid pattern")
}

/// Line that can hold a message or the model of a turn. Tool results are most of a transcript.
static USEFUL: LazyLock<bytes::Regex> =
    LazyLock::new(|| bytes::Regex::new(r#""(?:message|user_message|turn_context)""#).expect("valid pattern"));
/// Context that Codex writes into the prompt of a session.
static CONTEXT: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"(?s)\A(?:# AGENTS\.md instructions for [^\n]+\n+)?",
        r"(?:<INSTRUCTIONS>.*?</INSTRUCTIONS>\s*)?",
        r"(?:<environment_context>.*?</environment_context>\s*)?\z",
    ))
});
/// Record of a goal that the user set.
static GOAL: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r#"\A<codex_internal_context source="user_goal">\n"#,
        r"User set the goal: ([^\n]+)\n",
        r"(?:User set goal status: [^\n]+\n)?",
        r"</codex_internal_context>\z",
    ))
});
/// Attachments that Codex lists below a goal.
static GOAL_IMAGES: LazyLock<Regex> =
    LazyLock::new(|| compile(r"\n\nReferenced image files:(?:\n- \[Image #\d+\]: /[^\n]+)+\z"));
/// Tag that opens an attached picture.
static IMAGE_TAG: LazyLock<Regex> =
    LazyLock::new(|| compile(r#"(?s)\A(?:<image>|<image name=\[Image #\d+\] path=".*">)\z"#));
/// Mark of a free model.
static FREE_MARK: LazyLock<Regex> = LazyLock::new(|| compile(r"(?i)\(\s*free\s*\)"));
/// Word of a model name.
static WORD: LazyLock<Regex> = LazyLock::new(|| compile(r"[A-Za-z0-9]+"));

/// One prompt or reply.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Turn {
    /// Position of its record.
    #[serde(skip)]
    index: usize,
    /// `user` or `agent`.
    role: &'static str,
    /// Visible text.
    text: String,
    /// Sources of the attached pictures.
    #[serde(rename = "_images", skip_serializing_if = "Vec::is_empty")]
    images: Vec<String>,
    /// Kind of reply, such as `final_answer`.
    #[serde(skip_serializing_if = "String::is_empty")]
    phase: String,
    /// Time in UTC.
    #[serde(skip_serializing_if = "String::is_empty")]
    at: String,
    /// Model of the turn.
    #[serde(skip_serializing_if = "String::is_empty")]
    model: String,
    /// Reasoning effort of the turn.
    #[serde(skip_serializing_if = "String::is_empty")]
    effort: String,
}

/// Turns found so far. Codex records one prompt in up to three ways.
#[derive(Default)]
struct History {
    /// Whether to keep times, models and efforts.
    metadata: bool,
    /// Whether to keep replies.
    agent: bool,
    /// Model input that is marked as the user's.
    typed: Vec<Turn>,
    /// Input events.
    events: Vec<Turn>,
    /// Model input without a mark.
    plain: Vec<Turn>,
    /// Goals the user set.
    goals: Vec<Turn>,
    /// Replies.
    replies: Vec<Turn>,
    /// Current model.
    model: String,
    /// Current reasoning effort.
    effort: String,
}

/// Read the turns of a session.
///
/// Parameters: files - transcripts in order; metadata - keep times, models and efforts; agent - keep replies.
/// Returns: the turns in order, and log messages as `[level, text]`.
pub fn turns(files: &[PathBuf], metadata: bool, agent: bool) -> (Vec<Turn>, Vec<Value>) {
    let mut history = History { metadata, agent, ..History::default() };
    let (mut index, mut events) = (0, Vec::new());
    for path in files {
        let outcome = each_line(path, false, |line| {
            index += 1;
            if USEFUL.is_match(line) {
                if let Some(record) = extract::parse(line) {
                    history.add(index, &record);
                }
            }
        });
        if let Err(error) = outcome {
            let path = path.display();
            events.push(json!(["warning", format!("prompt history transcript read failed path={path} error={error}")]));
        }
    }
    (history.finish(), events)
}

impl History {
    /// Add the turn of one record.
    ///
    /// Parameters: index - position of the record; record - transcript record.
    /// Returns: None.
    fn add(&mut self, index: usize, record: &Value) {
        let payload = &record["payload"];
        match (record["type"].as_str(), payload["type"].as_str()) {
            (Some("turn_context"), _) if self.metadata => {
                if let Some(model) = payload.get("model") {
                    self.model = without_free(&one_line(model));
                }
                if let Some(effort) = payload.get("effort") {
                    self.effort = one_line(effort);
                }
            }
            (Some("event_msg"), Some("user_message")) => {
                let prompt = text(&payload["message"]);
                if !prompt.is_empty() && !is_context(&prompt) {
                    self.events.push(self.turn(index, record, prompt, event_images(payload)));
                }
            }
            (Some("response_item"), Some("message")) => match payload["role"].as_str() {
                Some("assistant") if self.agent => {
                    let reply = text(&payload["content"]);
                    if !reply.is_empty() {
                        let turn = self.turn(index, record, reply, Vec::new());
                        let phase = if self.metadata { plain(&payload["phase"]) } else { String::new() };
                        self.replies.push(Turn { role: "agent", phase, ..turn });
                    }
                }
                Some("user") => self.add_input(index, record),
                _ => {}
            },
            _ => {}
        }
    }

    /// Add one user message of the model input.
    ///
    /// Parameters: index - position of the record; record - transcript record.
    /// Returns: None.
    fn add_input(&mut self, index: usize, record: &Value) {
        let payload = &record["payload"];
        let prompt = input_text(&payload["content"]);
        let mut images = input_images(&payload["content"]);
        let kinds = payload["internal_chat_message_metadata_passthrough"]["content_item_kinds"].as_array();
        if kinds.is_some_and(|kinds| kinds.len() == 1 && kinds[0] == "user.goal") {
            if let Some((goal, attached)) = goal(&prompt) {
                if images.is_empty() {
                    images = attached;
                }
                self.goals.push(self.turn(index, record, goal, images));
            }
            return;
        }
        if prompt.is_empty() || is_context(&prompt) {
            return;
        }
        let turn = self.turn(index, record, prompt, images);
        match kinds {
            None => self.plain.push(turn),
            Some(kinds) if kinds.iter().filter_map(Value::as_str).any(is_user_kind) => self.typed.push(turn),
            Some(_) => {}
        }
    }

    /// Build a user turn with the current details.
    ///
    /// Parameters: index - position of the record; record - transcript record; text - prompt; images - picture sources.
    /// Returns: the turn.
    fn turn(&self, index: usize, record: &Value, text: String, images: Vec<String>) -> Turn {
        let at = match &record["timestamp"] {
            Value::String(time) if self.metadata => text_time(time),
            Value::Number(time) if self.metadata => number_time(time.as_f64().unwrap_or_default()),
            _ => String::new(),
        };
        let (model, effort) = (self.model.clone(), self.effort.clone());
        Turn { index, role: "user", text, images, phase: String::new(), at, model, effort }
    }

    /// Choose the best record of the prompts and order all turns.
    ///
    /// Parameters: None.
    /// Returns: the turns in order.
    fn finish(mut self) -> Vec<Turn> {
        for event in self.events.iter_mut().filter(|event| !event.images.is_empty()) {
            // Clipboard files are often gone; the model input keeps the picture itself.
            let same = self.plain.iter().filter(|input| !input.images.is_empty() && input.text == event.text);
            if let Some(input) = same.min_by_key(|input| input.index.abs_diff(event.index)) {
                event.images.clone_from(&input.images);
            }
        }
        let prompts = [self.typed, self.events, self.plain].into_iter().find(|turns| !turns.is_empty());
        let mut turns = prompts.unwrap_or_default();
        turns.append(&mut self.goals);
        turns.append(&mut self.replies);
        turns.sort_by_key(|turn| turn.index);
        turns
    }
}

/// Tell whether a kind of input comes from the user.
///
/// Parameters: kind - recorded kind.
/// Returns: true for user input other than goals.
fn is_user_kind(kind: &str) -> bool {
    kind.starts_with("user.") && !matches!(kind, "user.goal" | "user.goal.omitted")
}

/// Tell whether Codex wrote a text itself.
///
/// Parameters: text - stripped message text.
/// Returns: true for generated context.
fn is_context(text: &str) -> bool {
    text.starts_with("<codex_internal_context")
        || (text.ends_with("</INSTRUCTIONS>") || text.ends_with("</environment_context>")) && CONTEXT.is_match(text)
}

/// Read a goal.
///
/// Parameters: text - goal record.
/// Returns: the `/goal` prompt and its attachments, or None without a goal.
fn goal(text: &str) -> Option<(String, Vec<String>)> {
    let found = GOAL.captures(text)?;
    let recorded = extract::parse(found[1].as_bytes())?;
    let objective = strip(recorded.as_str()?);
    if objective.is_empty() {
        return None;
    }
    let (goal, list) = objective.split_at(GOAL_IMAGES.find(objective).map_or(objective.len(), |list| list.start()));
    let images = list.lines().filter(|line| line.starts_with("- "));
    let images = images.filter_map(|line| line.split_once("]: ")).map(|(_, path)| path.to_owned()).collect();
    Some((format!("/goal {}", strip(goal)), images))
}

/// Read the text of model input without the tags around pictures.
///
/// Parameters: content - message content.
/// Returns: the text.
fn input_text(content: &Value) -> String {
    let Some(parts) = content.as_array() else { return text(content) };
    let is_text = |part: &Value| part["type"] == "input_text";
    let mut tags = vec![false; parts.len()];
    for (index, window) in parts.windows(3).enumerate() {
        let [opening, image, closing] = window else { continue };
        if image["type"] == "input_image"
            && is_text(closing)
            && closing["text"] == "</image>"
            && is_text(opening)
            && opening["text"].as_str().is_some_and(|tag| IMAGE_TAG.is_match(tag))
        {
            tags[index] = true;
            tags[index + 2] = true;
        }
    }
    joined(parts.iter().zip(tags).filter(|(_, tag)| !tag).map(|(part, _)| part))
}

/// Read the pictures of model input.
///
/// Parameters: content - message content.
/// Returns: one source per picture.
fn input_images(content: &Value) -> Vec<String> {
    let parts = content.as_array().into_iter().flatten().filter(|part| part["type"] == "input_image");
    parts.map(|part| source(&part["image_url"], "image/png")).collect()
}

/// Read the pictures of an input event.
///
/// Codex moved them from `images` to `local_images`, and may keep both lists.
///
/// Parameters: payload - input event.
/// Returns: one source per picture of the longer list.
fn event_images(payload: &Value) -> Vec<String> {
    let list = |key: &str| payload[key].as_array().map_or(&[][..], Vec::as_slice);
    let (old, new) = (list("images"), list("local_images"));
    let longer = if new.len() > old.len() { new } else { old };
    longer.iter().map(|item| source(item, "image/png")).collect()
}

/// Write a field on one line.
///
/// Parameters: value - JSON value.
/// Returns: its words with single spaces.
fn one_line(value: &Value) -> String {
    plain(value).split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Drop the mark of a free model from its name.
///
/// Parameters: name - model name, such as `glm-5:free`.
/// Returns: the name without the word `free` and without loose separators.
fn without_free(name: &str) -> String {
    let name = FREE_MARK.replace_all(name, " ");
    let name = WORD.replace_all(&name, |word: &Captures| {
        if word[0].eq_ignore_ascii_case("free") { String::new() } else { word[0].to_owned() }
    });
    name.trim_matches(|letter: char| !letter.is_ascii_alphanumeric()).to_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A goal keeps its attachments apart.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn reads_goals() {
        let record = |objective: &str| {
            format!("<codex_internal_context source=\"user_goal\">\nUser set the goal: {objective}\n</codex_internal_context>")
        };
        let listed = record(r#""ship\n\nReferenced image files:\n- [Image #1]: /a b.png""#);
        assert_eq!(goal(&listed), Some(("/goal ship".into(), vec!["/a b.png".into()])));
        assert_eq!(goal(&record("5")), None);
    }

    /// Generated context is not a prompt, but a prompt may quote it.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn recognizes_context() {
        assert!(is_context("# AGENTS.md instructions for /a\n\n<INSTRUCTIONS>\nx\n</INSTRUCTIONS>"));
        assert!(!is_context("why <INSTRUCTIONS>x</INSTRUCTIONS>"));
    }

    /// Model names lose the mark of a free model.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn drops_the_free_mark() {
        assert_eq!(without_free("GLM 5 (free)"), "GLM 5");
        assert_eq!(without_free("deepseek-v3:free"), "deepseek-v3");
        assert_eq!(without_free("freedom-1"), "freedom-1");
    }
}
