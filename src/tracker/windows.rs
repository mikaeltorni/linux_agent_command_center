//! Wait for published CLI windows to finish.

use super::Tracker;
use crate::cli_windows::{done, select};
use serde_json::Value;
use std::time::Duration;

/// Pause between done-record reads.
const POLL: Duration = Duration::from_millis(200);
/// Shown when no selected window needs waiting.
const EMPTY: &str = "no instances detected that are in progress with these ids, or at all";

/// Print selected windows and wait for all of their identities to finish.
/// Parameters: tracker - published state and environment; selector - ids, workspaces or `all`.
/// Returns: zero when all finish, or 1 when no working window matches.
pub fn wait(tracker: &Tracker, selector: &str) -> u8 {
    eprintln!("tracker=<redacted> selector={selector}");
    let answer = select::answer(selector, &tracker.root);
    for line in answer.get("details").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str) {
        println!("{line}");
    }
    let waiting = answer.get("instance_ids").and_then(Value::as_array).map(|rows| {
        rows.iter().filter_map(Value::as_str).map(str::to_owned).collect::<Vec<String>>()
    });
    let env = done::env_path(None);
    let status = if let Some(waiting) = waiting {
        loop {
            let finished = done::read(env.as_deref());
            if waiting.iter().all(|id| finished.contains(id)) {
                break;
            }
            std::thread::sleep(POLL);
        }
        0
    } else {
        println!("{EMPTY}");
        1
    };
    eprintln!("result={status}");
    status
}
