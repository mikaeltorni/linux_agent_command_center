//! Project names, task text and terminal titles.

use crate::process::output_within;
use crate::pytext;
use crate::state::{expand_home, home_dir};
use crate::worktree::checkout;
use crate::worktree::git::resolve;
use serde::Deserialize;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

const GIT_TIMEOUT: Duration = Duration::from_secs(2);
const DESCRIPTION_LIMIT: usize = 120;
const TITLE_LIMIT: usize = 255;

/// One question from a caller. An empty path means the working directory.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Root { path: String },
    Name { path: String },
    Clean { text: String },
    CommandTask { command: String },
    Description { text: String },
    WindowTitle { text: String, project: String, worktree: String },
    PromptTitle { text: String, project: String },
}

/// Answer one question.
///
/// Parameters: query - decoded request.
/// Returns: the name, path or title.
pub fn answer(query: &Query) -> String {
    match query {
        Query::Root { path } => root(path),
        Query::Name { path } => display_name(path),
        Query::Clean { text } => clean(text),
        Query::CommandTask { command } => command_task(command),
        Query::Description { text } => description(text),
        Query::WindowTitle { text, project, worktree } => window_title(text, project, worktree),
        Query::PromptTitle { text, project } => prompt_title(text, project),
    }
}

/// Make a typed path absolute.
///
/// Parameters: path - path that may start with `~`; empty for the working directory.
/// Returns: the resolved path.
fn absolute(path: &str) -> PathBuf {
    let path = expand_home(pytext::strip(path), &home_dir());
    resolve(&path).unwrap_or(path)
}

/// Find the primary checkout, so that work resumes there and not in an old worktree.
///
/// Parameters: path - folder in any worktree.
/// Returns: the primary checkout, or the folder itself outside Git.
fn root(path: &str) -> String {
    let folder = absolute(path);
    let primary = checkout::find(&folder)
        .filter(|found| found.common.file_name().is_some_and(|name| name == ".git"))
        .and_then(|found| found.common.parent().map(Path::to_path_buf));
    primary.unwrap_or(folder).to_string_lossy().into_owned()
}

/// Read the last part of a path.
///
/// Parameters: path - path text.
/// Returns: the last part, empty for a root or blank path.
fn last_part(path: &str) -> &str {
    path.split('/').rfind(|part| !part.is_empty() && *part != ".").unwrap_or("")
}

/// Turn a project path into words.
///
/// Parameters: path - project path or name.
/// Returns: the capitalized name, or "Project".
fn display_name(path: &str) -> String {
    let name = Some(last_part(path)).filter(|name| !name.is_empty()).unwrap_or(path);
    let mut words = String::new();
    for character in name.chars() {
        match character {
            '-' | '_' if words.ends_with('\0') => {}
            '-' | '_' => words.push('\0'),
            other => words.push(other),
        }
    }
    let words = words.replace('\0', " ");
    let mut rest = pytext::strip(&words).chars();
    match rest.next() {
        Some(first) => first.to_uppercase().chain(rest).collect(),
        None => "Project".into(),
    }
}

/// Prepare a prompt for display.
///
/// Parameters: text - prompt as typed.
/// Returns: one line without the `RAW:` and `/goal` markers.
fn clean(text: &str) -> String {
    let words: Vec<&str> = text.split(pytext::is_space).filter(|word| !word.is_empty()).collect();
    let line = words.join(" ");
    let line = line.strip_prefix("RAW:").unwrap_or(&line).trim_start();
    match line.strip_prefix("/goal") {
        Some(rest) if rest.is_empty() || rest.starts_with(' ') => rest.trim_start().into(),
        _ => line.into(),
    }
}

/// Split plain command words with shell quoting.
///
/// Parameters: command - command text.
/// Returns: the words, or None for an open quote or escape.
fn words(command: &str) -> Option<Vec<String>> {
    let mut found = Vec::new();
    let mut word: Option<String> = None;
    let mut characters = command.chars();
    while let Some(character) = characters.next() {
        match character {
            ' ' | '\t' | '\r' | '\n' => found.extend(word.take()),
            '\\' => word.get_or_insert_default().push(characters.next()?),
            '\'' => {
                let word = word.get_or_insert_default();
                loop {
                    match characters.next()? {
                        '\'' => break,
                        other => word.push(other),
                    }
                }
            }
            '"' => {
                let word = word.get_or_insert_default();
                loop {
                    match characters.next()? {
                        '"' => break,
                        '\\' => match characters.next()? {
                            escaped @ ('"' | '\\') => word.push(escaped),
                            other => word.extend(['\\', other]),
                        },
                        other => word.push(other),
                    }
                }
            }
            other => word.get_or_insert_default().push(other),
        }
    }
    found.extend(word);
    Some(found)
}

/// Read the task from a launch command.
///
/// Parameters: command - command text.
/// Returns: the prompt after a known agent name, or the whole command.
fn command_task(command: &str) -> String {
    match words(command).as_deref() {
        Some([]) => String::new(),
        Some([program, prompt @ ..])
            if !prompt.is_empty()
                && matches!(last_part(program).to_lowercase().as_str(), "codex" | "qwen" | "api") =>
        {
            clean(&prompt.join(" "))
        }
        _ => clean(command),
    }
}

/// Shorten text and mark the cut.
///
/// Parameters: text - text to limit; limit - characters to keep.
/// Returns: the text, with "..." when it was longer.
fn shorten(text: &str, limit: usize) -> String {
    match text.char_indices().nth(limit) {
        Some((end, _)) => format!("{}...", text[..end].trim_end_matches(pytext::is_space)),
        None => text.into(),
    }
}

/// Describe a task in a title.
///
/// Parameters: text - prompt.
/// Returns: the short description, or "Agent".
fn description(text: &str) -> String {
    let cleaned = clean(text);
    let shown = if cleaned.is_empty() { pytext::strip(text) } else { &cleaned };
    if shown.is_empty() { "Agent".into() } else { shorten(shown, DESCRIPTION_LIMIT) }
}

/// Build a window title from the task and its worktree.
///
/// Parameters: text - prompt; project - project path; worktree - worktree path, preferred when set.
/// Returns: the title. A primary checkout is shown as "no worktree".
fn window_title(text: &str, project: &str, worktree: &str) -> String {
    let folder = absolute(if worktree.is_empty() { project } else { worktree });
    let name = |path: &Path| path.file_name().map(|name| name.to_string_lossy().into_owned());
    let found = checkout::find(&folder);
    let label = found.as_ref().and_then(|found| name(&found.top)).or_else(|| name(&folder));
    let label = label.unwrap_or_else(|| "main".into());
    let repository = found.and_then(|found| found.common.parent().and_then(name));
    let repository = repository.unwrap_or_else(|| {
        if project.is_empty() {
            return label.clone();
        }
        let typed = expand_home(pytext::strip(project), &home_dir());
        last_part(&typed.to_string_lossy()).to_owned()
    });
    let label = if label == repository { "no worktree" } else { &label };
    format!("{} - {label}", description(text))
}

/// Read the branch of a checkout.
///
/// Parameters: project - project path.
/// Returns: the branch or "detached"; None outside Git or for a blank path.
fn branch(project: &str) -> Option<String> {
    if matches!(pytext::strip(project), "" | ".") {
        return None;
    }
    let mut command = Command::new("git");
    command.arg("-C").arg(absolute(project)).args(["rev-parse", "--abbrev-ref", "HEAD"]);
    let output = output_within(&mut command, GIT_TIMEOUT).ok()?;
    let output = String::from_utf8_lossy(&output);
    match pytext::strip(&output) {
        "" => None,
        "HEAD" => Some("detached".into()),
        name => Some(name.into()),
    }
}

/// Build a terminal title from a prompt, the project and its branch.
///
/// Parameters: text - prompt; project - project path.
/// Returns: the title, cut to fit a terminal.
fn prompt_title(text: &str, project: &str) -> String {
    let context = match branch(project) {
        Some(branch) => format!("{} · {branch}", display_name(project)),
        None => display_name(project),
    };
    let raw = pytext::strip(text);
    if raw.is_empty() {
        return context;
    }
    let length = context.chars().count();
    if length >= TITLE_LIMIT - 4 {
        let end = context.char_indices().nth(TITLE_LIMIT - 3).map_or(context.len(), |(end, _)| end);
        return format!("{}...", context[..end].trim_end_matches(pytext::is_space));
    }
    let cleaned = clean(raw);
    let shown = if cleaned.is_empty() { raw.chars().take(40).collect() } else { cleaned };
    format!("{} · {context}", shorten(&shown, TITLE_LIMIT - 4 - length))
}
