//! Aggregate local calendar events for the workspace and visible checkouts.
use super::daily_runtime::counts;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

type Totals = BTreeMap<String, u128>;

#[derive(Deserialize)]
pub struct Event {
    repo: String,
    day: String,
    user: String,
    name: String,
    kind: String,
    detected: bool,
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Origin {
        remote: String,
    },
    Stars {
        entries: Vec<Event>,
        repositories: BTreeSet<String>,
    },
    Snapshot {
        entries: Vec<Event>,
        slugs: BTreeMap<String, String>,
        usage: Value,
        refreshed: Value,
    },
}

#[derive(Default)]
struct Stars {
    nets: BTreeMap<String, BTreeMap<String, i64>>,
    names: BTreeMap<String, BTreeMap<String, String>>,
}

impl Stars {
    /// Remember the first display name and net detected changes by actor.
    /// Parameters: self - target calendar; event - local event.
    /// Returns: None.
    fn record(&mut self, event: &Event) {
        eprintln!("self=<calendar> event=<activity>");
        self.names
            .entry(event.day.clone())
            .or_default()
            .entry(event.user.clone())
            .or_insert_with(|| event.name.clone());
        if event.detected {
            *self
                .nets
                .entry(event.day.clone())
                .or_default()
                .entry(event.user.clone())
                .or_default() += if event.kind == "starred" { 1 } else { -1 };
        }
        eprintln!("None");
    }

    /// Build sorted actor lists and daily counts.
    /// Parameters: self - accumulated calendar.
    /// Returns: public star fields.
    fn fields(&self) -> Value {
        eprintln!("self=<calendar>");
        let (mut gains, mut losses, mut actors) =
            (BTreeMap::new(), BTreeMap::new(), BTreeMap::new());
        for (day, nets) in &self.nets {
            let (mut added, mut removed) = (vec![], vec![]);
            for (user, net) in nets {
                let name = &self.names[day][user];
                if *net > 0 {
                    added.push(name)
                } else if *net < 0 {
                    removed.push(name)
                }
            }
            added.sort();
            removed.sort();
            if !added.is_empty() {
                gains.insert(day, added.len());
            }
            if !removed.is_empty() {
                losses.insert(day, removed.len());
            }
            if !added.is_empty() || !removed.is_empty() {
                actors.insert(day, json!({"added":added,"removed":removed}));
            }
        }
        let result = json!({"stars":gains,"minus_stars":losses,"star_actors":actors});
        eprintln!("result=<star fields>");
        result
    }
}

/// Accumulate each selected event once per scope.
/// Parameters: entries - projected records; repositories - visible origins.
/// Returns: workspace and per-origin calendars.
fn calendars(
    entries: Vec<Event>,
    repositories: BTreeSet<String>,
) -> (Stars, BTreeMap<String, Stars>) {
    eprintln!("entries=<activity> repositories=<origins>");
    let mut all = Stars::default();
    let mut projects = BTreeMap::<String, Stars>::new();
    for event in entries {
        if repositories.contains(&event.repo)
            && matches!(event.kind.as_str(), "starred" | "unstarred")
        {
            all.record(&event);
            projects
                .entry(event.repo.clone())
                .or_default()
                .record(&event);
        }
    }
    eprintln!("result=<calendars>");
    (all, projects)
}

/// Sum positive integer observations without imposing harness date limits.
/// Parameters: totals - destination calendar; raw - candidate observations.
/// Returns: None.
fn accumulate(totals: &mut Totals, raw: &Value) {
    eprintln!("totals=<calendar> raw=<usage>");
    for (day, value) in raw.as_object().into_iter().flatten() {
        if let Some(n) = value.as_u64().filter(|n| *n > 0) {
            *totals.entry(day.clone()).or_default() += u128::from(n);
        }
    }
    eprintln!("None");
}

/// Prefer daily totals and replace only fresh Vibe measurements.
/// Parameters: usage - collector snapshot; refreshed - Vibe console counts.
/// Returns: totals and validated per-harness calendars.
fn reconcile(
    usage: &Value,
    refreshed: &Value,
) -> (Totals, BTreeMap<String, super::daily_runtime::Tokens>) {
    eprintln!("usage=<snapshot> refreshed=<counts>");
    let mut totals = Totals::new();
    accumulate(&mut totals, &usage["daily"]);
    if totals.is_empty() {
        for days in usage["by_project"]
            .as_object()
            .into_iter()
            .flat_map(|m| m.values())
        {
            accumulate(&mut totals, days);
        }
    }
    let mut harnesses: BTreeMap<_, _> = usage["daily_by_harness"]
        .as_object()
        .into_iter()
        .flatten()
        .map(|(kind, days)| (kind.clone(), counts(days)))
        .filter(|(_, days)| !days.is_empty())
        .collect();
    for (day, count) in counts(refreshed) {
        let old = harnesses
            .entry("vibe".to_owned())
            .or_default()
            .insert(day.clone(), count)
            .unwrap_or_default();
        let total = totals.entry(day).or_default();
        *total = total.saturating_sub(u128::from(old)) + u128::from(count);
    }
    eprintln!("result=<usage calendars>");
    (totals, harnesses)
}

/// Attribute nested working directories to visible projects.
/// Parameters: entries - events; slugs - checkout origins; usage - token snapshot; refreshed - console counts.
/// Returns: workspace fields, project fields and harness totals.
fn snapshot(
    entries: Vec<Event>,
    slugs: BTreeMap<String, String>,
    usage: Value,
    refreshed: Value,
) -> Value {
    eprintln!("entries=<activity> slugs=<origins> usage=<snapshot> refreshed=<counts>");
    let (all, stars) = calendars(
        entries,
        slugs.values().filter(|s| !s.is_empty()).cloned().collect(),
    );
    let (totals, harnesses) = reconcile(&usage, &refreshed);
    let mut daily = all.fields();
    daily["tokens"] = json!(totals);
    let mut projects = BTreeMap::new();
    let empty = Stars::default();
    for (path, slug) in slugs {
        let mut fields = stars.get(&slug).unwrap_or(&empty).fields();
        let mut tokens = Totals::new();
        let prefix = format!("{path}/");
        for (cwd, days) in usage["by_project"].as_object().into_iter().flatten() {
            if cwd == &path || cwd.starts_with(&prefix) {
                accumulate(&mut tokens, days);
            }
        }
        fields["tokens"] = json!(tokens);
        fields["slug"] = json!(slug);
        projects.insert(path, fields);
    }
    let result = json!([daily, projects, harnesses]);
    eprintln!("result=<snapshot>");
    result
}

/// Route decoded activity requests.
/// Parameters: operation - typed calendar request.
/// Returns: JSON response or serialization error.
pub fn answer(operation: Operation) -> Result<Value, serde_json::Error> {
    eprintln!("operation=<activity>");
    let result = match operation {
        Operation::Origin { remote } => {
            json!(crate::github_activity::slug(&remote).unwrap_or_default())
        }
        Operation::Stars {
            entries,
            repositories,
        } => {
            let (all, _) = calendars(entries, repositories);
            let mut fields = all.fields();
            fields["nets"] = json!(all.nets);
            fields
        }
        Operation::Snapshot {
            entries,
            slugs,
            usage,
            refreshed,
        } => snapshot(entries, slugs, usage, refreshed),
    };
    eprintln!("result=<activity>");
    Ok(result)
}
