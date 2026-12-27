//! Match locally recorded conversations to the launch that created them.
use serde_json::Value;
use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::os::unix::fs::MetadataExt;
use std::path::Path;

const READERS: usize = 4;
struct Session {
    name: String,
    modified: f64,
    children: Vec<String>,
}

/// Read one conversation and the child IDs owned by that conversation.
/// Parameters: path - candidate directory.
/// Returns: session metadata, skipping unrelated files and disappeared directories.
fn session(path: &Path) -> Option<Session> {
    eprintln!("path={path:?}");
    let result = path
        .metadata()
        .ok()
        .filter(|info| info.is_dir())
        .map(|info| {
            let name = path
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            let children = fs::read_dir(path.join("subagents"))
                .into_iter()
                .flatten()
                .flatten()
                .filter(|item| item.path().is_dir())
                .map(|item| item.file_name().to_string_lossy().into_owned())
                .filter(|id| id != &name)
                .collect();
            Session {
                name,
                modified: info.mtime() as f64 + info.mtime_nsec() as f64 / 1e9,
                children,
            }
        });
    eprintln!("result=<session metadata>");
    result
}

/// Rank unclaimed main sessions before workers while retaining directory order on ties.
/// Parameters: root - encoded project directory; since - launch epoch; blocked - claimed identifiers.
/// Returns: selected ID, empty if absent, or a directory read error.
pub fn grok(root: &Path, since: Option<f64>, blocked: &HashSet<String>) -> Result<String, String> {
    eprintln!("root={root:?} since={since:?} blocked={blocked:?}");
    let paths = if root.is_dir() {
        fs::read_dir(root)
            .map_err(|e| e.to_string())?
            .map(|entry| entry.map(|e| e.path()))
            .collect::<Result<Vec<_>, _>>()
            .map_err(|e| e.to_string())?
    } else {
        Vec::new()
    };
    let sessions = std::thread::scope(|scope| {
        let jobs: Vec<_> = paths
            .chunks(paths.len().div_ceil(READERS).max(1))
            .map(|chunk| {
                scope.spawn(move || {
                    chunk
                        .iter()
                        .filter_map(|path| session(path))
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        jobs.into_iter()
            .flat_map(|job| job.join().expect("session reader"))
            .collect::<Vec<_>>()
    });
    let children: HashSet<_> = sessions.iter().flat_map(|s| &s.children).collect();
    let result = sessions
        .iter()
        .rev()
        .filter(|s| {
            !blocked.contains(&s.name) && since.is_none_or(|start| s.modified >= start - 2.0)
        })
        .max_by(|a, b| {
            children
                .contains(&b.name)
                .cmp(&children.contains(&a.name))
                .then_with(|| a.modified.total_cmp(&b.modified))
        })
        .map(|s| s.name.clone())
        .unwrap_or_default();
    eprintln!("result={result}");
    Ok(result)
}

/// Check a native event or message before the first assistant turn.
/// Parameters: row - decoded record; expected - initial command text; images - launch attachment paths.
/// Returns: a terminal match decision or None to keep reading.
fn evidence(row: &Value, expected: &str, images: &[&str]) -> Option<bool> {
    eprintln!("row=<redacted record> expected=<redacted prompt> images=<redacted attachments>");
    let payload = &row["payload"];
    let result = match (row["type"].as_str(), payload["type"].as_str()) {
        (Some("event_msg"), Some("thread_goal_updated")) => expected
            .strip_prefix("/goal ")
            .filter(|goal| !goal.is_empty())
            .and_then(|goal| {
                let objective = payload["goal"]["objective"].as_str()?;
                (objective == goal
                    || (!images.is_empty()
                        && objective
                            .strip_prefix(goal)
                            .is_some_and(|tail| tail.starts_with("\n\nReferenced image files:\n"))))
                .then_some(true)
            }),
        (Some("response_item"), Some("message")) => match payload["role"].as_str() {
            Some("assistant") => Some(false),
            Some("user") => {
                let parts = payload["content"]
                    .as_array()
                    .map(Vec::as_slice)
                    .unwrap_or_default();
                let attached = parts.iter().any(|part| part["type"] == "input_image");
                parts
                    .iter()
                    .filter(|part| part["type"] == "input_text")
                    .filter_map(|part| part["text"].as_str())
                    .any(|text| {
                        text == expected
                            || (attached
                                && images
                                    .iter()
                                    .any(|path| text.contains(&format!("path=\"{path}\""))))
                    })
                    .then_some(true)
            }
            _ => None,
        },
        _ => None,
    };
    eprintln!("result={result:?}");
    result
}

/// Match an opening prompt, accepting metadata alone when the launch lacks a saved prompt.
/// Parameters: path - rollout; command - saved launch arguments; prompt - original copied text.
/// Returns: whether the rollout belongs to this launch.
pub fn codex(path: &Path, command: &[String], prompt: &str) -> bool {
    eprintln!("path={path:?} command=<redacted command> prompt=<redacted prompt>");
    let expected = command.last().map(String::as_str).unwrap_or_default();
    let result = prompt.is_empty()
        || !expected.starts_with(prompt)
        || File::open(path).is_ok_and(|file| {
            let images = command
                .windows(2)
                .filter(|pair| pair[0] == "--image")
                .map(|pair| pair[1].as_str())
                .collect::<Vec<_>>();
            BufReader::new(file)
                .lines()
                .find_map(|line| {
                    match line
                        .ok()
                        .and_then(|line| serde_json::from_str::<Value>(&line).ok())
                    {
                        Some(row) => evidence(&row, expected, &images),
                        None => Some(false),
                    }
                })
                .unwrap_or(false)
        });
    eprintln!("result={result}");
    result
}
