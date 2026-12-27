//! Records who starred, unstarred and forked the registered projects.
//!
//! GitHub does not report removals, so each check compares the current users
//! with the ones saved by the previous check.

mod events;
mod fetch;
pub(crate) use fetch::slug;
mod sources;

pub use sources::Settings;

use crate::tracker::Object;
use crate::{atomic_file, clock};
use events::Log;
use serde_json::{json, Value};
use std::{io, path::Path};

/// Check every registered project once and save what changed.
///
/// Parameters: settings - file locations; now - epoch seconds.
/// Returns: the number of new events, or the first file error.
pub fn poll(settings: &Settings, now: f64) -> io::Result<usize> {
    let detected_at = clock::iso_time(now.trunc());
    let activity = settings.state.join("github_activity.json");
    let baselines = settings.state.join("github_activity_snapshots.json");
    let mut snapshots = sources::read_snapshots(&baselines);
    let mut log = Log::default();
    log.extend(sources::read_entries(&activity));
    log.extend(sources::notes_entries(settings));
    let mut fresh = 0;
    for project in sources::project_paths(&settings.registry) {
        let Some(current) = fetch::snapshot(&project) else { continue };
        let key = current.slug.to_lowercase();
        let previous = snapshots.get(&key);
        fresh += log.extend(events::changes(previous.map(|value| &value["stars"]), previous.map(|value| &value["forks"]), &current, &detected_at));
        snapshots.insert(key, json!({"slug": current.slug, "stars": current.stars, "forks": current.forks}));
    }
    save(&activity, &json!({"updated_at": detected_at, "entries": log.latest()}))?;
    save(&baselines, &Value::Object(snapshots))?;
    eprintln!("github_activity::poll fresh={fresh}");
    Ok(fresh)
}

/// Replace a private JSON file.
///
/// Parameters: path - file to replace; document - new contents.
/// Returns: nothing, or the first file error.
fn save(path: &Path, document: &Value) -> io::Result<()> {
    atomic_file::write(path, &format!("{document}\n"), 0o600)
}

/// Users of one repository, each with the time of the star or fork.
struct Snapshot {
    slug: String,
    stars: Object,
    forks: Object,
}
