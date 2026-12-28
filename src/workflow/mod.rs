//! Workflow plans and their checkpoints, shared with the Python tracker.
//!
//! The agent writes the Markdown plan. ACC records prompts in
//! `<plan>.request.json` and turn ends in `<plan>.completion.json`, both under
//! the lock `<plan>.request.lock`.
pub mod activity;
pub mod checkpoint;
pub mod cycle;
mod display;
pub(crate) use display::timing;
pub mod plan;
pub mod progress;
pub mod row;

use std::fs::{self, Metadata};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

/// Resolve a project directory or explicit plan.
/// Parameters: source - project directory or Markdown file.
/// Returns: the plan path.
pub fn plan_path(source: &Path) -> PathBuf {
    if source.extension().is_some_and(|extension| extension == "md") {
        source.to_path_buf()
    } else {
        source.join("tmp/workflow.md")
    }
}

/// List the plans of subagents working beside a parent plan.
/// Parameters: plan - parent plan.
/// Returns: regular Markdown files in name order.
pub fn agent_plans(plan: &Path) -> Vec<PathBuf> {
    let mut plans: Vec<PathBuf> = fs::read_dir(plan.with_extension("agents"))
        .into_iter()
        .flatten()
        .flatten()
        .filter(|entry| entry.file_type().is_ok_and(|kind| kind.is_file()))
        .map(|entry| entry.path())
        .filter(|path| path.to_string_lossy().ends_with(".md"))
        .collect();
    plans.sort();
    plans
}

/// Read a modification time.
/// Parameters: metadata - file metadata.
/// Returns: nanoseconds since the epoch.
pub fn modified_ns(metadata: &Metadata) -> i64 {
    metadata.mtime() * 1_000_000_000 + metadata.mtime_nsec()
}

/// Read the clock.
/// Parameters: none.
/// Returns: nanoseconds since the epoch.
pub fn now_ns() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |elapsed| elapsed.as_nanos() as i64)
}

/// Identify the current contents of a plan and everything that affects it.
/// Parameters: plan - plan path.
/// Returns: inode, modification time and size of each file, None for a missing one.
pub fn signature(plan: &Path) -> Vec<Option<(u64, i64, u64)>> {
    [plan.to_path_buf(), plan.with_extension("request.json"), plan.with_extension("completion.json")]
        .into_iter()
        .chain(agent_plans(plan))
        .map(|path| fs::metadata(path).ok().map(|m| (m.ino(), modified_ns(&m), m.size())))
        .collect()
}
