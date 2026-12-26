//! Look up the latest session recorded by a Codex-compatible launcher.
use crate::{
    state::{expand_home, home_dir},
    token_usage::walk,
    worktree::git::resolve,
};
use serde_json::Value;
use std::{
    cmp::Reverse,
    fs::File,
    io::{BufRead, BufReader},
    path::{Path, PathBuf},
    thread,
};

const READERS: usize = 4;

/// Locate the provider session directory.
/// Parameters: kind - provider; home - optional explicit configuration directory.
/// Returns: directory containing the provider's rollouts.
fn root(kind: &str, home: &str) -> PathBuf {
    eprintln!("kind={kind} home={home}");
    let base = home_dir();
    let folder = if !home.is_empty() {
        expand_home(home, &base)
    } else if kind == "codex" {
        base.join(".codex")
    } else {
        base.join(format!(".codex-{kind}"))
    };
    let result = folder.join("sessions");
    eprintln!("result={result:?}");
    result
}

/// Sort the regular rollout files newest first.
/// Parameters: root - session directory.
/// Returns: candidate paths in priority order.
fn candidates(root: &Path) -> Vec<PathBuf> {
    eprintln!("root={root:?}");
    let mut paths = Vec::new();
    walk(root, ".jsonl", &mut paths);
    let mut entries = thread::scope(|scope| {
        let jobs: Vec<_> = paths
            .chunks(paths.len().div_ceil(READERS).max(1))
            .map(|chunk| {
                scope.spawn(move || {
                    chunk
                        .iter()
                        .filter_map(|path| {
                            let info = path.metadata().ok()?;
                            if !info.is_file() {
                                return None;
                            }
                            Some((Reverse(info.modified().ok()?), path))
                        })
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        jobs.into_iter()
            .flat_map(|job| job.join().expect("rollout metadata reader"))
            .collect::<Vec<_>>()
    });
    entries.sort_by_key(|(stamp, _)| *stamp);
    let result = entries.into_iter().map(|(_, path)| path.clone()).collect();
    eprintln!("result=<redacted session paths>");
    result
}

/// Read the first session metadata record and match its project.
/// Parameters: path - rollout file; wanted - resolved project filter.
/// Returns: matching identifier, including empty IDs, or None to try an older file.
fn matching(path: &Path, wanted: Option<&Path>) -> Option<String> {
    eprintln!("path=<redacted session path> wanted={wanted:?}");
    let result = (|| {
        for line in BufReader::new(File::open(path).ok()?).lines() {
            let row: Value = serde_json::from_str(&line.ok()?).ok()?;
            if row["type"] != "session_meta" {
                continue;
            }
            let payload = &row["payload"];
            if let (Some(wanted), Some(cwd)) =
                (wanted, payload["cwd"].as_str().filter(|s| !s.is_empty()))
            {
                if resolve(Path::new(cwd)).ok()?.as_path() != wanted {
                    return None;
                }
            }
            return Some(payload["id"].as_str().unwrap_or("").to_owned());
        }
        None
    })();
    eprintln!("result=<redacted session ID>");
    result
}

/// Find the most recent session, stopping at the first matching metadata.
/// Parameters: folder - session root; cwd - optional project path.
/// Returns: session identifier or an empty string.
pub fn lookup(folder: &Path, cwd: &str) -> String {
    eprintln!("folder={folder:?} cwd={cwd}");
    let wanted = if cwd.is_empty() {
        None
    } else {
        resolve(Path::new(cwd)).ok()
    };
    let result = candidates(folder)
        .iter()
        .find_map(|path| matching(path, wanted.as_deref()))
        .unwrap_or_default();
    eprintln!("result=<redacted session ID>");
    result
}

/// Print the newest matching session ID.
/// Parameters: kind - provider; cwd - optional project; home - optional configuration directory.
/// Returns: zero for a match or one when no ID is available.
pub fn show(kind: &str, cwd: &str, home: &str) -> u8 {
    eprintln!("kind={kind} cwd={cwd} home={home}");
    let id = lookup(&root(kind, home), cwd);
    let status = if id.is_empty() {
        1
    } else {
        println!("{id}");
        0
    };
    eprintln!("result={status}");
    status
}
