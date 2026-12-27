//! Reads the users of a repository through `git` and `gh`.

use super::Snapshot;
use crate::tracker::Object;
use regex_lite::Regex;
use serde_json::Value;
use std::path::Path;
use std::process::{Command, Stdio};

/// Read the current stars and forks of a checkout's GitHub origin.
///
/// Parameters: project - checkout directory.
/// Returns: the users, or None when it has no GitHub origin or a call fails.
pub fn snapshot(project: &Path) -> Option<Snapshot> {
    let slug = slug(&output(project, "1", &["git", "remote", "get-url", "origin"])?)?;
    let stars = pages(project, &["-H", "Accept: application/vnd.github.star+json", &format!("repos/{slug}/stargazers")])?;
    let forks = pages(project, &[&format!("repos/{slug}/forks")])?;
    eprintln!("fetch::snapshot slug={slug}");
    Some(Snapshot { stars: users(&stars, "user", "starred_at"), forks: users(&forks, "owner", "created_at"), slug })
}

/// Find the repository in a remote address.
///
/// Parameters: remote - address of the origin.
/// Returns: lower-case `owner/repository`, or None for another host.
pub(crate) fn slug(remote: &str) -> Option<String> {
    eprintln!("remote=<origin>");
    let pattern = Regex::new(r"(?i)github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$").expect("valid pattern");
    let result = pattern.captures(remote.trim())
        .map(|found| format!("{}/{}", &found[1], &found[2]).to_lowercase());
    eprintln!("result=<repository>");
    result
}

/// Read every page of one GitHub list.
///
/// Parameters: project - working directory; arguments - options and address.
/// Returns: the decoded pages, or None when the call fails.
fn pages(project: &Path, arguments: &[&str]) -> Option<Value> {
    let text = output(project, "20", &[&["gh", "api", "--paginate", "--slurp"], arguments].concat())?;
    if text.is_empty() {
        return Some(Value::Array(Vec::new()));
    }
    serde_json::from_str(&text).ok()
}

/// Run a command with a time limit.
///
/// Parameters: project - working directory; seconds - limit; command - program and arguments.
/// Returns: its output, or None when it fails or takes too long.
fn output(project: &Path, seconds: &str, command: &[&str]) -> Option<String> {
    let answer = Command::new("timeout").arg(seconds).args(command).current_dir(project).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    eprintln!("fetch::output program={} status={}", command[0], answer.status);
    answer.status.success().then(|| String::from_utf8(answer.stdout).ok())?
}

/// Collect the users of the decoded pages.
///
/// Parameters: pages - list of lists; actor - field holding the user; time - field holding the time.
/// Returns: time by user name.
fn users(pages: &Value, actor: &str, time: &str) -> Object {
    let mut found = Object::new();
    for item in pages.as_array().into_iter().flatten().filter_map(Value::as_array).flatten() {
        if let (Some(name), Some(when)) = (item[actor]["login"].as_str(), item[time].as_str()) {
            if !name.is_empty() && !when.is_empty() {
                found.insert(name.into(), when.into());
            }
        }
    }
    found
}
