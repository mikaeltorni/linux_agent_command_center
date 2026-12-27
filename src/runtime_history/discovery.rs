//! Discover native transcripts without assigning ambiguous launches.
use super::capture;
use crate::{
    clock,
    pytext::{is_space, strip},
    worktree::git::resolve,
};
use serde::Deserialize;
use serde_json::{json, Number, Value};
use std::{
    collections::HashSet,
    fs::{self, File},
    io::{BufRead, BufReader},
    os::unix::fs::MetadataExt,
    path::{Path, PathBuf},
    thread,
};

const READERS: usize = 4;

/// Inspect independent filesystem entries while preserving their original order.
/// Parameters: items - paths or metadata; inspect - read-only operation for each item.
/// Returns: successful observations in discovery order.
pub(crate) fn collect<T: Sync, R: Send>(items: &[T], inspect: impl Fn(&T) -> Option<R> + Sync) -> Vec<R> {
    eprintln!("items=<paths> inspect=<callback>");
    let result = thread::scope(|scope| {
        let workers: Vec<_> = items
            .chunks(items.len().div_ceil(READERS).max(1))
            .map(|chunk| scope.spawn(|| chunk.iter().filter_map(&inspect).collect::<Vec<_>>()))
            .collect();
        workers
            .into_iter()
            .flat_map(|job| job.join().expect("history reader"))
            .collect()
    });
    eprintln!("result=<observations>");
    result
}

/// Preserve file aliases and avoid traversing directory links.
/// Parameters: roots - configured provider session directories.
/// Returns: JSONL file names in root and directory discovery order.
pub fn files(roots: &[PathBuf]) -> Vec<PathBuf> {
    eprintln!("roots=<session directories>");
    let groups = collect(roots, |root| {
        let mut stack = vec![root.clone()];
        let mut found = Vec::new();
        while let Some(dir) = stack.pop() {
            let mut children = Vec::new();
            for entry in fs::read_dir(dir).into_iter().flatten().flatten() {
                let path = entry.path();
                if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
                    children.push(path);
                } else if entry.file_name().as_encoded_bytes().ends_with(b".jsonl")
                    && path.is_file()
                {
                    found.push(path);
                }
            }
            stack.extend(children.into_iter().rev());
        }
        Some(found)
    });
    let result = groups.into_iter().flatten().collect();
    eprintln!("result=<rollouts>");
    result
}

#[derive(Deserialize)]
pub struct Launch {
    root: PathBuf,
    project: PathBuf,
    since: Option<Number>,
    blocked: HashSet<String>,
    command: Vec<String>,
    prompt: String,
}

/// Read native timestamps, interpreting zone-free values in the host time zone.
/// Parameters: raw - session metadata timestamp.
/// Returns: epoch seconds when valid.
fn started(raw: &str) -> Option<f64> {
    eprintln!("raw={raw}");
    let result = clock::parse_iso(raw).map(|micros| {
        let seconds = micros as f64 / 1e6;
        if raw.get(10..).is_some_and(|s| s.contains(['Z', '+', '-'])) {
            seconds
        } else {
            clock::from_local(seconds)
        }
    });
    eprintln!("result={result:?}");
    result
}

/// Require a matching account, project, time and opening prompt before accepting a rollout.
/// Parameters: path - transcript; project - resolved working directory; launch - registration evidence.
/// Returns: unclaimed runtime ID when all available evidence agrees.
fn candidate(path: &Path, project: &Path, launch: &Launch) -> Option<String> {
    eprintln!("path=<rollout> project={project:?} launch=<redacted>");
    let result = (|| {
        let line = BufReader::new(File::open(path).ok()?)
            .lines()
            .next()?
            .ok()?;
        let item: Value = serde_json::from_str(&line).ok()?;
        let meta = &item["payload"];
        let id = strip(meta["id"].as_str()?);
        if item["type"] != "session_meta"
            || id.is_empty()
            || launch.blocked.contains(id)
            || resolve(Path::new(meta["cwd"].as_str().unwrap_or_default())).ok()? != project
        {
            return None;
        }
        let time = started(meta["timestamp"].as_str()?)?;
        if launch
            .since
            .as_ref()
            .and_then(Number::as_f64)
            .is_some_and(|t| time < t - 2.0)
        {
            return None;
        }
        capture::codex(path, &launch.command, &launch.prompt).then(|| id.to_owned())
    })();
    eprintln!("result=<private id>");
    result
}

/// Refuse to guess between multiple equally plausible conversations.
/// Parameters: launch - runtime metadata and prompt.
/// Returns: unique matching ID or empty text.
pub fn select(launch: &Launch) -> String {
    eprintln!("launch=<redacted>");
    let result = resolve(&launch.project)
        .map(|project| {
            let paths = files(std::slice::from_ref(&launch.root));
            let ids: HashSet<_> = collect(&paths, |path| candidate(path, &project, launch))
                .into_iter()
                .collect();
            if ids.len() == 1 {
                ids.into_iter().next().unwrap_or_default()
            } else {
                String::new()
            }
        })
        .unwrap_or_default();
    eprintln!("result=<private id>");
    result
}

/// Read a file modification timestamp from its nanosecond fields.
/// Parameters: path - file or provider directory.
/// Returns: modification epoch or None for a missing entry.
fn modified(path: &Path) -> Option<f64> {
    eprintln!("path=<private path>");
    let result = path
        .metadata()
        .ok()
        .map(|m| m.mtime() as f64 + m.mtime_nsec() as f64 / 1e9);
    eprintln!("result={result:?}");
    result
}

/// Apply the restore time window to existing transcripts.
/// Parameters: paths - matching files; since - optional launch time.
/// Returns: whether all files are readable and a candidate is recent enough.
pub fn recent(paths: &[PathBuf], since: Option<f64>) -> bool {
    eprintln!("paths=<matches> since={since:?}");
    let result = !paths.is_empty()
        && since.is_none_or(|t| {
            let times = collect(paths, |path| modified(path));
            times.len() == paths.len() && times.iter().any(|time| *time >= t - 2.0)
        });
    eprintln!("result={result}");
    result
}

/// Validate stored rollout identity before allowing a restore.
/// Parameters: root - session directory; id - native ID; command - launch arguments; prompt - saved input for Codex; since - creation epoch.
/// Returns: whether the provider has matching evidence.
pub fn exists(
    root: &PathBuf,
    id: &str,
    command: &[String],
    prompt: Option<&str>,
    since: Option<f64>,
) -> bool {
    eprintln!("root=<sessions> id=<private> command=<launch> prompt=<redacted> since={since:?}");
    let matches: Vec<_> = files(std::slice::from_ref(root))
        .into_iter()
        .filter(|path| {
            path.file_stem()
                .is_some_and(|name| name.to_string_lossy().contains(id))
        })
        .collect();
    let result = recent(&matches, since)
        && prompt.is_none_or(|text| {
            matches
                .iter()
                .any(|path| capture::codex(path, command, text))
        });
    eprintln!("result={result}");
    result
}

/// Extract the first plain text block, excluding command wrappers.
/// Parameters: row - Claude user event.
/// Returns: normalized menu label.
fn label(row: &Value) -> String {
    eprintln!("row=<user event>");
    let content = &row["message"]["content"];
    let text = content
        .as_str()
        .or_else(|| content.as_array()?.iter().find(|p| p["type"] == "text")?["text"].as_str())
        .unwrap_or_default();
    let result = if strip(text).starts_with('<') {
        String::new()
    } else {
        text.split(is_space)
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join(" ")
    };
    eprintln!("result=<private label>");
    result
}

/// Read the first usable directory and label without scanning an entire conversation.
/// Parameters: path - transcript; home - fallback working directory; time - modification epoch.
/// Returns: picker row or None when the transcript disappeared.
fn summary(path: &Path, home: &Path, time: f64) -> Option<Value> {
    eprintln!("path=<transcript> home={home:?} time={time}");
    let mut cwd = String::new();
    let mut title = String::new();
    for line in BufReader::new(File::open(path).ok()?).lines().take(80) {
        let Ok(row) = serde_json::from_str::<Value>(&line.ok()?) else {
            continue;
        };
        if cwd.is_empty() {
            cwd = row["cwd"].as_str().unwrap_or_default().into()
        }
        if title.is_empty() {
            match row["type"].as_str() {
                Some("summary") => title = row["summary"].as_str().unwrap_or_default().into(),
                Some("user") => title = label(&row),
                _ => {}
            }
        }
        if !cwd.is_empty() && !title.is_empty() {
            break;
        }
    }
    if cwd.is_empty() {
        cwd = home.to_string_lossy().into_owned()
    }
    if title.is_empty() {
        title = "(no summary)".into()
    }
    let result =
        json!({"session_id":path.file_stem()?.to_str()?,"cwd":cwd,"label":title,"mtime":time});
    eprintln!("result=<session row>");
    Some(result)
}

/// Rank Claude transcripts across project directories before opening the selected files.
/// Parameters: home - user home; limit - Python slice endpoint.
/// Returns: newest first picker rows with descending path tie breaks.
pub fn claude(home: &Path, limit: i64) -> Vec<Value> {
    eprintln!("home={home:?} limit={limit}");
    let projects: Vec<_> = fs::read_dir(home.join(".claude/projects"))
        .into_iter()
        .flatten()
        .flatten()
        .collect();
    let mut paths: Vec<_> = collect(&projects, |project| {
        let rows: Vec<_> = fs::read_dir(project.path())
            .ok()?
            .flatten()
            .filter_map(|file| {
                let path = file.path();
                if !file.file_name().as_encoded_bytes().ends_with(b".jsonl") {
                    return None;
                }
                Some((modified(&path)?, path))
            })
            .collect();
        Some(rows)
    })
    .into_iter()
    .flatten()
    .collect();
    paths.sort_unstable_by(|a, b| b.0.total_cmp(&a.0).then_with(|| b.1.cmp(&a.1)));
    paths.truncate(if limit < 0 {
        paths.len().saturating_sub(limit.unsigned_abs() as usize)
    } else {
        limit as usize
    });
    let result = collect(&paths, |(time, path)| summary(path, home, *time));
    eprintln!("result=<session rows>");
    result
}
