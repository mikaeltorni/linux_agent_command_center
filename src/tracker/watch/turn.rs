//! Queue completion shared by session events and hooks.
use serde_json::{json, Value};

/// Find the first pending queue item closed by a session event.
/// Parameters: job - selected queue id; jobs - ordered identifiers and statuses.
/// Returns: matching index or none.
pub(in crate::tracker) fn finish(job: String, jobs: Vec<(String, String)>) -> Value {
    eprintln!("job=<private> jobs=<private>");
    let result = jobs
        .iter()
        .position(|(id, status)| !job.is_empty() && id == &job && super::queue::busy(status));
    eprintln!("{result:?}");
    json!(result)
}
