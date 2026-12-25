//! The event log and the comparison that fills it.

use super::Snapshot;
use crate::tracker::Object;
use serde_json::{json, Value};
use std::collections::{BTreeSet, HashSet};

const FIELDS: [&str; 5] = ["kind", "repository", "username", "occurred_at", "detected_at"];
const KINDS: [&str; 3] = ["starred", "unstarred", "forked"];
/// Older events are dropped.
const LIMIT: usize = 500;

/// Valid events in the order they were added, without repeats.
#[derive(Default)]
pub struct Log {
    entries: Vec<Value>,
    seen: HashSet<[String; 4]>,
}

impl Log {
    /// Add the valid events that are not in the log yet.
    ///
    /// Parameters: items - events of any origin.
    /// Returns: the number of added events.
    pub fn extend(&mut self, items: Vec<Value>) -> usize {
        let before = self.entries.len();
        for entry in items.iter().filter_map(valid) {
            let text = |name: &str| entry[name].as_str().unwrap_or_default();
            let key = [text("kind").into(), text("repository").to_lowercase(), text("username").to_lowercase(), text("occurred_at").into()];
            if self.seen.insert(key) {
                self.entries.push(entry);
            }
        }
        self.entries.len() - before
    }

    /// Return the newest events.
    ///
    /// Parameters: none.
    /// Returns: at most `LIMIT` events, oldest first.
    pub fn latest(&self) -> &[Value] {
        &self.entries[self.entries.len().saturating_sub(LIMIT)..]
    }
}

/// Keep the known fields of a complete event.
///
/// Parameters: item - decoded JSON value.
/// Returns: the event, or None when a field is missing or the kind is unknown.
fn valid(item: &Value) -> Option<Value> {
    let mut entry = Object::new();
    for name in FIELDS {
        let text = item.get(name)?.as_str().filter(|text| !text.is_empty())?;
        entry.insert(name.into(), text.into());
    }
    KINDS.contains(&entry["kind"].as_str()?).then_some(Value::Object(entry))
}

/// List the users of a repository that appear in one mapping only.
///
/// Parameters: users - mapping to list; other - mapping whose users are left out.
/// Returns: user names in order.
fn missing<'a>(users: &'a Object, other: &Object) -> BTreeSet<&'a String> {
    users.keys().filter(|name| !other.contains_key(*name)).collect()
}

/// Compare a repository with its previous check.
///
/// The first check records the current stars only, because the forks and
/// removals before it are unknown.
/// Parameters: stars, forks - saved users, or None on the first check;
/// current - users now; detected_at - time of this check.
/// Returns: the events between the two checks.
pub fn changes(stars: Option<&Value>, forks: Option<&Value>, current: &Snapshot, detected_at: &str) -> Vec<Value> {
    let empty = Object::new();
    let old_stars = stars.and_then(Value::as_object).unwrap_or(&empty);
    let event = |kind: &str, username: &str, occurred_at: &Value| {
        json!({"kind": kind, "repository": current.slug, "username": username, "occurred_at": occurred_at, "detected_at": detected_at})
    };
    let mut events: Vec<Value> = missing(&current.stars, old_stars).into_iter().map(|name| event("starred", name, &current.stars[name])).collect();
    // A removal has no time of its own.
    events.extend(missing(old_stars, &current.stars).into_iter().map(|name| event("unstarred", name, &detected_at.into())));
    if let Some(old_forks) = forks.and_then(Value::as_object) {
        events.extend(missing(&current.forks, old_forks).into_iter().map(|name| event("forked", name, &current.forks[name])));
    }
    eprintln!("events::changes events={}", events.len());
    events
}
