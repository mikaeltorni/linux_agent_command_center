//! The totals that outlive the history files, and the document other programs read.

use super::vibe::{Console, CONSOLE};
use super::{add_tokens, positive, proxy, sources, Days, Projects, Usage};
use crate::{atomic_file, clock, tracker};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::path::{Path, MAIN_SEPARATOR};

/// Totals of every history file, and the account each belongs to.
#[derive(Clone, Default, PartialEq)]
pub struct Retained {
    files: BTreeMap<String, Projects>,
    accounts: BTreeMap<String, String>,
}

/// Read the valid totals of a day map.
///
/// Parameters: value - JSON object.
/// Returns: positive tokens by day.
pub fn days(value: &Value) -> Days {
    value.as_object().into_iter().flatten().map(|(day, tokens)| (day.clone(), positive(tokens))).filter(|(_, tokens)| *tokens > 0).collect()
}

/// Replace a private JSON file.
///
/// Parameters: path - file; document - new contents.
/// Returns: nothing; a failure is printed.
pub fn save(path: &Path, document: &Value) {
    if let Err(error) = atomic_file::write(path, &document.to_string(), 0o600) {
        eprintln!("cannot save {}: {error}", path.display());
    }
}

impl Retained {
    /// Read the saved totals.
    ///
    /// Parameters: state - tracker state directory.
    /// Returns: the totals; damaged entries are left out.
    pub fn read(state: &Path) -> Self {
        let files = tracker::read_or_empty(&state.join("token_usage_sources.json"));
        let accounts = tracker::read_or_empty(&state.join("token_usage_source_ids.json"));
        let projects = |value: Value| -> Option<Projects> {
            Some(value.as_object()?.iter().filter(|(_, row)| row.is_object()).map(|(name, row)| (name.clone(), days(row))).collect())
        };
        Self {
            files: files.into_iter().filter_map(|(file, value)| Some((file, projects(value)?))).collect(),
            accounts: accounts.into_iter().filter_map(|(file, name)| Some((file, name.as_str()?.to_string()))).collect(),
        }
    }

    /// Save the totals when they changed.
    ///
    /// Parameters: state - tracker state directory; before - totals as they were read.
    /// Returns: nothing.
    pub fn save(&self, state: &Path, before: &Self) {
        if self.files != before.files {
            save(&state.join("token_usage_sources.json"), &json!(self.files));
        }
        if self.accounts != before.accounts {
            save(&state.join("token_usage_source_ids.json"), &json!(self.accounts));
        }
    }

    /// Take over the current totals of a history file.
    ///
    /// Parameters: file - its path; account - directory of the CLI; usage - what it reports.
    /// Returns: nothing; a file without reports keeps its earlier totals.
    pub fn update(&mut self, file: &str, account: &str, usage: &Usage) {
        self.accounts.entry(file.to_string()).or_insert_with(|| account.to_string());
        if usage.known {
            self.files.insert(file.to_string(), usage.projects.clone());
        }
    }

    /// Take over the web console of Vibe and drop sources that were replaced.
    ///
    /// Parameters: state - tracker state directory; console - saved console totals.
    /// Returns: nothing.
    pub fn replace_old(&mut self, state: &Path, console: &Console) {
        // Antigravity once was counted from its status stream.
        let streams = format!("{}{MAIN_SEPARATOR}", super::resolve(&state.join("antigravity")).display());
        let mut old = |stale: &dyn Fn(&str) -> bool| {
            let names: Vec<_> = self.files.keys().filter(|file| stale(file)).cloned().collect();
            for name in names {
                self.files.remove(&name);
                self.accounts.remove(&name);
            }
        };
        old(&|file| file.starts_with(&streams) && file.ends_with(".jsonl"));
        if console.days.is_empty() {
            old(&|file| file.starts_with(CONSOLE));
        } else {
            self.files.insert(console.source.clone(), Projects::from([(String::new(), console.days.clone())]));
            self.accounts.entry(console.source.clone()).or_insert_with(|| "vibe-admin".to_string());
        }
    }

    /// Choose the totals to count. Of the copies of a Codex session the fullest counts.
    ///
    /// Parameters: none.
    /// Returns: CLI kind and totals of every source.
    fn unique(&self) -> Vec<(&'static str, &Projects)> {
        let mut chosen: BTreeMap<(&'static str, &str), (i64, &Projects)> = BTreeMap::new();
        for (file, projects) in &self.files {
            let kind = sources::kind(self.accounts.get(file).map_or("", String::as_str));
            let total = projects.values().flat_map(Days::values).sum();
            let key = (kind, sources::session_name(kind, file));
            if chosen.get(&key).is_none_or(|known| total > known.0) {
                chosen.insert(key, (total, projects));
            }
        }
        chosen.into_iter().map(|((kind, _), (_, projects))| (kind, projects)).collect()
    }

    /// Publish the daily totals.
    ///
    /// Parameters: home - home directory; state - tracker state directory; console - saved console totals.
    /// Returns: nothing.
    pub fn publish(&self, home: &Path, state: &Path, console: &Console) {
        let mut kinds: BTreeMap<&str, Days> = BTreeMap::new();
        let mut projects = Projects::new();
        for (kind, source) in self.unique() {
            for (project, days) in source {
                for (day, tokens) in days {
                    add_tokens(&mut projects, project, day, *tokens);
                    if !kind.is_empty() {
                        *kinds.entry(kind).or_default().entry(day.clone()).or_default() += tokens;
                    }
                }
            }
        }
        for (day, tokens) in proxy::daily(&home.join(".pxpipe/events.jsonl"), &state.join("pxpipe_token_usage.json")) {
            let days = kinds.entry("claude").or_default();
            let missing = tokens - days.get(&day).copied().unwrap_or(0);
            if missing > 0 {
                add_tokens(&mut projects, "", &day, missing);
                days.insert(day, tokens);
            }
        }
        kinds.retain(|_, days| !days.is_empty());
        let mut daily = Days::new();
        for (day, tokens) in projects.values().flatten() {
            *daily.entry(day.clone()).or_default() += tokens;
        }
        save(
            &state.join("daily_token_usage.json"),
            &json!({
                "updated_at": clock::iso_micros(clock::now_micros()),
                "token_metric": "processed",
                "daily": daily,
                "daily_by_harness": kinds,
                "by_project": projects,
                "vibe_admin": {
                    "enabled": console.enabled,
                    "login_required": console.login_required,
                    "fetched_day": console.fetched_day,
                    "error": console.error,
                },
            }),
        );
    }
}
