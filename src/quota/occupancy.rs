//! Find out whether an agent may be using a Codex account.
//!
//! A probe must not run beside real work, so every doubt counts as in use.

use super::accounts::{resolve, Account};
use super::{ask_tmux, rollout, variable};
use crate::state::{home_dir, registry};
use crate::tracker::scan::{current_names, environment, parent_and_start};
use crate::tracker::{boot_id, flag, pid, read_or_empty, rows, text, Object, Tracker};
use crate::clock;
use regex_lite::Regex;
use serde_json::Value;
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

const STATUS_PROGRAM: &str = "agentic-cli-status";

/// Tell whether an account has an agent that is not known to be idle.
/// Parameters: tracker - tracker files; account - account to check; commands - current processes.
/// Returns: true when the account must be left alone, or a registry error.
pub fn account_in_use(tracker: &Tracker, account: &Account, commands: &HashMap<i32, Vec<String>>) -> io::Result<bool> {
    if account.home.is_empty() {
        return Ok(true);
    }
    let home = resolve(&account.home);
    let state = live_table(tracker);
    let mut panes = None;
    let (mut busy, mut idle_wrappers, mut idle_features) = (HashSet::new(), HashSet::new(), HashSet::new());
    for (id, words) in commands {
        if !words.iter().take(3).any(|word| matches!(file_name(word), "codex" | "codex-native")) {
            continue;
        }
        let env = environment(*id);
        if env.is_empty() {
            return Ok(true);
        }
        let value = |key: &str| env.get(key).map(String::as_str).unwrap_or_default();
        if codex_home(value("CODEX_HOME")) != home {
            continue;
        }
        let parent = parent_and_start(*id).0;
        if value("ACC_SKIP_TRACKER") == "1" {
            let reader = words[1..] == ["app-server", "--stdio"] && commands.get(&parent).is_some_and(|words| file_name(&words[0]) == STATUS_PROGRAM);
            if reader || panes.get_or_insert_with(status_panes).contains(value("TMUX_PANE")) {
                continue;
            }
        }
        if words.ends_with(&["app-server".into(), "--analytics-default-enabled".into()]) && is_idle_editor(*id, &words[0], parent) {
            continue;
        }
        let feature = value("ACC_FEATURE_KEY");
        let agent = rows(&state, "agents").find(|(token, _)| *token == value("ACC_RUN_ID")).map(|(_, agent)| agent);
        if commands.contains_key(&parent) && agent.is_some_and(|agent| is_idle_agent(agent, parent, &home, feature, *id)) {
            idle_wrappers.insert(parent);
            idle_features.insert(feature.to_string());
        } else {
            busy.insert(*id);
        }
    }
    if busy.difference(&idle_wrappers).next().is_some() {
        return Ok(true);
    }
    idle_features.remove("");
    Ok(live_sessions(tracker, "codex")?.iter().any(|env| {
        let Some(env) = env else { return true };
        let value = |key: &str| env.get(key).map(String::as_str).unwrap_or_default();
        let (path, instance) = (value("CODEX_HOME"), value("ACC_CODEX_INSTANCE"));
        let same = (!path.is_empty() && resolve(path) == home) || instance == account.id.to_string() || (path.is_empty() && instance.is_empty());
        same && !idle_features.contains(value("ACC_FEATURE_KEY"))
    }))
}

/// Read the agent table of this boot.
/// Parameters: tracker - tracker files.
/// Returns: the table, empty when it is unreadable or from an earlier boot.
pub fn live_table(tracker: &Tracker) -> Object {
    let state = read_or_empty(&tracker.root.join("state.json"));
    if text(&state, "boot_id") == boot_id() { state } else { Object::new() }
}

/// List the saved sessions that are open in tmux.
/// Parameters: tracker - tracker files; kind - agent kind.
/// Returns: the launch environment of each, None for a damaged one, or a registry error.
pub fn live_sessions(tracker: &Tracker, kind: &str) -> io::Result<Vec<Option<HashMap<String, String>>>> {
    let sessions = registry::sessions(&tracker.root)?;
    let saved: Vec<&Object> = sessions.values().filter_map(Value::as_object).filter(|row| text(row, "kind").eq_ignore_ascii_case(kind) && flag(row, "tmux_name")).collect();
    if saved.is_empty() {
        return Ok(Vec::new());
    }
    let names = ask_tmux(&["list-sessions", "-F", "#{session_name}"]);
    let names: HashSet<&str> = names.lines().collect();
    let open = saved.into_iter().filter(|row| names.contains(text(row, "tmux_name")));
    Ok(open
        .map(|row| match row.get("launch_env") {
            Some(Value::Object(env)) => Some(current_names(env.iter().filter_map(|(key, value)| Some((key.clone(), value.as_str()?.to_string()))).collect())),
            Some(value) if crate::nvidia_proxy::translate::truthy(value) => None,
            _ => Some(HashMap::new()),
        })
        .collect())
}

/// Read the file name of a program.
/// Parameters: path - program path.
/// Returns: its last part.
fn file_name(path: &str) -> &str {
    Path::new(path).file_name().and_then(|name| name.to_str()).unwrap_or_default()
}

/// Locate the account that a process uses.
/// Parameters: value - its CODEX_HOME, maybe empty.
/// Returns: the resolved directory.
fn codex_home(value: &str) -> PathBuf {
    if value.is_empty() { resolve(&home_dir().join(".codex").to_string_lossy()) } else { resolve(value) }
}

/// List the tmux panes in which the status program reads Codex quotas.
/// Parameters: none.
/// Returns: the pane identifiers.
fn status_panes() -> HashSet<String> {
    let config = variable("XDG_CONFIG_HOME").map_or_else(|| home_dir().join(".config"), PathBuf::from);
    let config = read_or_empty(&config.join("agentic-cli-status/config.json"));
    let session = config.get("tmux").and_then(|tmux| tmux.get("session")).and_then(Value::as_str).filter(|name| !name.is_empty()).unwrap_or(STATUS_PROGRAM);
    let window = Regex::new("^codex(?:-[0-9]+)?$").expect("constant pattern");
    let panes = ask_tmux(&["list-panes", "-a", "-F", "#{pane_id}\t#{session_name}\t#{window_name}"]);
    let own = panes.lines().filter_map(|line| match line.split('\t').collect::<Vec<_>>()[..] {
        [pane, name, title] if name == session && window.is_match(title) => Some(pane.to_string()),
        _ => None,
    });
    own.collect()
}

/// Recognize the Codex extension of Cursor while no conversation is open in it.
/// Parameters: id - process; program - its path; parent - its parent process.
/// Returns: true for an idle extension.
fn is_idle_editor(id: i32, program: &str, parent: i32) -> bool {
    let extension = Regex::new(r"/\.cursor/extensions/openai\.chatgpt-[^/]+/bin/[^/]+/codex$").expect("constant pattern");
    let editor = extension.is_match(program) && fs::read_link(format!("/proc/{parent}/exe")).is_ok_and(|path| path.file_name().is_some_and(|name| name == "cursor"));
    editor && rollout::open_files(id).is_ok_and(|files| files.is_empty())
}

/// Tell whether a tracked agent has finished its turn.
/// Parameters: agent - its row; wrapper - process that waits for it; home - account directory;
///   feature - its feature key; id - the Codex process.
/// Returns: true only when the row belongs to this process and nothing is running.
fn is_idle_agent(agent: &Object, wrapper: i32, home: &Path, feature: &str, id: i32) -> bool {
    let same = text(agent, "kind") == "codex" && pid(agent, "pid") == wrapper && flag(agent, "codex_home") && resolve(text(agent, "codex_home")) == home && text(agent, "feature_key") == feature;
    let resting = agent.get("active_turn") == Some(&Value::Bool(false)) && !flag(agent, "active_turn_id") && !flag(agent, "session_completion_pending_hook");
    if !same || !resting {
        return false;
    }
    flag(agent, "active_completed_at") || clock::parse_iso(text(agent, "started_at")).is_some_and(|since| rollout::finished_since(id, home, since))
}
