//! Tells when files in a checkout last changed.
//!
//! Terminal activity is a weak sign of work: a redrawn pane looks fresh while
//! its files are hours old. The newest dirty file or the last commit is exact.

use crate::process::output_within;
use crate::pytext::strip;
use std::collections::HashMap;
use std::ffi::OsStr;
use std::fs;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{LazyLock, Mutex, PoisonError};
use std::thread;
use std::time::{Duration, Instant};

const DEFAULT_TTL: f64 = 15.0;
const TTL_VARIABLE: &str = "ACC_WORKTREE_CHANGE_TTL_SECONDS";
/// Dirty files examined per checkout, so a stray build folder stays cheap.
const MAX_STATUS_PATHS: usize = 400;
const GIT_TIMEOUT: Duration = Duration::from_secs(5);
const MAX_WORKERS: usize = 4;

/// Last answer per path, with the time it was asked for.
static CACHE: LazyLock<Mutex<HashMap<String, (Instant, i64)>>> = LazyLock::new(Mutex::default);

/// Read how long an answer stays valid.
///
/// Parameters: value - text of the setting, or None when unset.
/// Returns: seconds, never negative; the default for unusable text.
fn lifetime(value: Option<&str>) -> f64 {
    value.and_then(|text| strip(text).parse::<f64>().ok()).map_or(DEFAULT_TTL, |seconds| seconds.max(0.0))
}

/// List the changed files in `git status --porcelain -z` output.
///
/// Parameters: payload - raw output.
/// Returns: paths relative to the checkout, without the old names of renamed files.
fn status_paths(payload: &[u8]) -> Vec<&Path> {
    let mut records = payload.split(|byte| *byte == 0);
    let mut paths = Vec::new();
    while paths.len() < MAX_STATUS_PATHS {
        let Some(record) = records.next() else { break };
        if record.len() < 4 {
            continue;
        }
        paths.push(Path::new(OsStr::from_bytes(&record[3..])));
        if record[..2].iter().any(|status| matches!(status, b'R' | b'C')) {
            records.next();
        }
    }
    paths
}

/// Ask Git about a checkout without writing its index.
///
/// Parameters: root - checkout; arguments - Git arguments.
/// Returns: its output, empty when Git cannot answer.
fn git(root: &Path, arguments: &[&str]) -> Vec<u8> {
    let mut command = Command::new("git");
    command.args(["--no-optional-locks", "-C"]).arg(root).args(arguments);
    output_within(&mut command, GIT_TIMEOUT).unwrap_or_default()
}

/// Find when a checkout last changed.
///
/// Parameters: root - checkout or plain folder.
/// Returns: epoch seconds, or 0 when the folder is missing.
fn newest_change(root: &Path) -> i64 {
    if !root.is_dir() {
        return 0;
    }
    let modified = |path: &Path| fs::metadata(path).map_or(0, |data| data.mtime());
    let status = git(root, &["status", "--porcelain", "-z"]);
    let edited = status_paths(&status).into_iter().map(|path| modified(&root.join(path))).max().unwrap_or(0);
    let head = git(root, &["log", "-1", "--format=%ct"]);
    let committed = strip(&String::from_utf8_lossy(&head)).parse().unwrap_or(0);
    match edited.max(committed) {
        // Outside Git, the folder's own time still moves when files come and go.
        newest if newest <= 0 => modified(root),
        newest => newest,
    }
}

/// Find when several checkouts last changed, reusing recent answers.
///
/// Parameters: paths - checkouts; repeated and blank ones are asked once or not at all.
/// Returns: epoch seconds per path, 0 when unknown.
pub fn change_times(paths: &[String]) -> HashMap<String, i64> {
    let lifetime = lifetime(std::env::var(TTL_VARIABLE).ok().as_deref());
    let asked = Instant::now();
    let mut result = HashMap::new();
    let mut stale: Vec<&str> = Vec::new();
    {
        let cache = CACHE.lock().unwrap_or_else(PoisonError::into_inner);
        for path in paths.iter().map(|path| strip(path)).filter(|path| !path.is_empty()) {
            match cache.get(path) {
                Some((at, epoch)) if asked.duration_since(*at).as_secs_f64() < lifetime => {
                    result.insert(path.to_string(), *epoch);
                }
                _ if stale.contains(&path) => {}
                _ => stale.push(path),
            }
        }
    }
    let next = AtomicUsize::new(0);
    let found = Mutex::new(Vec::new());
    thread::scope(|scope| {
        for _ in 0..stale.len().min(MAX_WORKERS) {
            scope.spawn(|| {
                while let Some(path) = stale.get(next.fetch_add(1, Ordering::Relaxed)) {
                    let epoch = newest_change(Path::new(path));
                    found.lock().unwrap_or_else(PoisonError::into_inner).push((path.to_string(), epoch));
                }
            });
        }
    });
    let mut cache = CACHE.lock().unwrap_or_else(PoisonError::into_inner);
    for (path, epoch) in found.into_inner().unwrap_or_else(PoisonError::into_inner) {
        cache.insert(path.clone(), (asked, epoch));
        result.insert(path, epoch);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A rename lists its old name as a second record, which is not a changed file.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn status_paths_skip_old_names() {
        let paths = status_paths(b"R  new.py\0old.py\0 M other.py\0?? caf\xe9\0");
        let expected = [&b"new.py"[..], b"other.py", b"caf\xe9"].map(|name| Path::new(OsStr::from_bytes(name)));
        assert_eq!(paths, expected);
        assert!(status_paths(b"").is_empty());
        assert_eq!(status_paths(&b"?? f\0".repeat(MAX_STATUS_PATHS + 5)).len(), MAX_STATUS_PATHS);
    }

    /// Unusable settings fall back to the default.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn lifetime_accepts_only_numbers() {
        let read = [None, Some(" 3 "), Some("-2"), Some("soon")].map(lifetime);
        assert_eq!(read, [DEFAULT_TTL, 3.0, 0.0, DEFAULT_TTL]);
    }
}
