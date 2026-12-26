//! Tokens that the CLIs report in their own history files.
//!
//! Only reported counters are used; nothing is estimated from text. Daily
//! totals outlive the history files they were read from.

mod databases;
mod documents;
mod logs;
mod protobuf;
mod proxy;
mod rates;
mod retained;
mod scanner;
mod sources;
mod tail;
pub mod vibe;

pub use scanner::Scanner;
pub(crate) use sources::{kind, walk};

use crate::clock;
use serde_json::Value;
use std::collections::BTreeMap;
use std::path::{Component, Path, PathBuf};

/// Tokens by local day.
pub type Days = BTreeMap<String, i64>;
/// Days by project directory; the empty name means no known project.
pub type Projects = BTreeMap<String, Days>;

/// What one history file reports.
#[derive(Clone, Default)]
pub struct Usage {
    /// Processed tokens by project and day.
    pub projects: Projects,
    /// Time and generated tokens of the reports the rate windows can reach.
    pub recent: Vec<(f64, i64)>,
    /// All generated tokens of the file.
    pub total: i64,
    /// Whether the file has any report.
    pub known: bool,
}

impl Usage {
    /// Add one report.
    ///
    /// Parameters: at - epoch seconds; tokens - generated; processed - with input; project - directory; since - start of the longest rate window.
    /// Returns: nothing.
    pub fn add(&mut self, at: f64, tokens: i64, processed: i64, project: &str, since: f64) {
        self.known = true;
        self.total += tokens;
        if at > since {
            self.recent.push((at, tokens));
        }
        if processed > 0 {
            add_tokens(&mut self.projects, project, &clock::local_date(at), processed);
        }
    }
}

/// Add tokens to a day of a project.
///
/// Parameters: projects - totals; project - directory; day - date; tokens - amount.
/// Returns: nothing.
fn add_tokens(projects: &mut Projects, project: &str, day: &str, tokens: i64) {
    if !projects.contains_key(project) {
        projects.insert(project.to_string(), Days::new());
    }
    let days = projects.get_mut(project).expect("the project was just added");
    match days.get_mut(day) {
        Some(total) => *total += tokens,
        None => {
            days.insert(day.to_string(), tokens);
        }
    }
}

/// Read a time as epoch seconds, from a number or ISO text.
///
/// Parameters: value - JSON value; large numbers are milliseconds.
/// Returns: the time, or None.
pub(crate) fn timestamp(value: &Value) -> Option<f64> {
    if let Some(text) = value.as_str() {
        let seconds = clock::parse_iso(text)? as f64 / 1e6;
        let zoned = text.ends_with('Z') || text.get(10..).is_some_and(|time| time.contains(['+', '-']));
        return Some(if zoned { seconds } else { clock::from_local(seconds) });
    }
    let number = value.as_f64().filter(|number| number.is_finite())?;
    Some(if number > 1e12 { number / 1000.0 } else { number })
}

/// Read a counter that has to be positive.
///
/// Parameters: value - JSON value.
/// Returns: the count, zero for anything else.
fn positive(value: &Value) -> i64 {
    value.as_i64().filter(|count| *count > 0).unwrap_or(0)
}

/// Read a field, preferring the first name that has a value.
///
/// Parameters: value - JSON object; names - field names.
/// Returns: the first value that is not empty, zero or false.
fn first<'a>(value: &'a Value, names: &[&str]) -> &'a Value {
    names.iter().map(|name| &value[*name]).find(|found| filled(found)).unwrap_or(&Value::Null)
}

/// Tell whether a value counts as true.
///
/// Parameters: value - JSON value.
/// Returns: false for null, false, zero and anything empty.
pub(crate) fn filled(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(flag) => *flag,
        Value::Number(number) => number.as_f64() != Some(0.0),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(map) => !map.is_empty(),
    }
}

/// Name the project of a working directory. A linked worktree counts for its project.
///
/// Parameters: directory - recorded working directory.
/// Returns: the project directory, or nothing for a path that is not absolute.
fn project_key(directory: &str) -> String {
    if !directory.starts_with('/') {
        return String::new();
    }
    let path = resolve(Path::new(directory));
    let parts: Vec<_> = path.components().collect();
    if let Some(index) = parts.iter().position(|part| part.as_os_str() == ".worktrees") {
        if let Some(project) = parts.get(index + 1) {
            let live: PathBuf = parts[..index].iter().chain([project]).collect();
            return live.to_string_lossy().into_owned();
        }
    }
    path.to_string_lossy().into_owned()
}

/// Resolve links in the part of a path that exists.
///
/// Parameters: path - absolute path.
/// Returns: the resolved path.
fn resolve(path: &Path) -> PathBuf {
    let mut resolved = PathBuf::from("/");
    for part in path.components() {
        match part {
            Component::ParentDir => {
                resolved.pop();
            }
            Component::Normal(name) => {
                resolved.push(name);
                if resolved.is_symlink() {
                    resolved = resolved.canonicalize().unwrap_or(resolved);
                }
            }
            _ => {}
        }
    }
    resolved
}

/// The project of consecutive records, which mostly share one directory.
#[derive(Default)]
struct Project {
    directory: String,
    key: String,
}

impl Project {
    /// Name the project of a directory.
    ///
    /// Parameters: directory - recorded working directory.
    /// Returns: the project directory.
    fn of(&mut self, directory: &str) -> &str {
        if self.directory != directory {
            self.directory = directory.to_string();
            self.key = project_key(directory);
        }
        &self.key
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Worktrees belong to their project, also when they are gone.
    ///
    /// Parameters: none.
    /// Returns: nothing.
    #[test]
    fn names_projects() {
        for (directory, project) in [
            ("/nowhere/.worktrees/widget/widget_fix-a/src", "/nowhere/widget"),
            ("/nowhere/widget/../other/", "/nowhere/other"),
            ("/nowhere/.worktrees", "/nowhere/.worktrees"),
            ("relative", ""),
            ("", ""),
        ] {
            assert_eq!(project_key(directory), project, "{directory}");
        }
    }

    /// Times come as seconds, milliseconds or text.
    ///
    /// Parameters: none.
    /// Returns: nothing.
    #[test]
    fn reads_times() {
        for value in [json!(1_790_000_000), json!(1_790_000_000_000_i64), json!("2026-09-21T14:13:20Z"), json!("2026-09-21T16:13:20+02:00")] {
            assert_eq!(timestamp(&value), Some(1_790_000_000.0), "{value}");
        }
        for value in [json!(null), json!(true), json!("soon"), json!([])] {
            assert_eq!(timestamp(&value), None, "{value}");
        }
    }
}
