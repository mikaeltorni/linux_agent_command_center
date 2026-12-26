//! Finds the terminals of agents and minimizes, restores and tiles them.

use crate::process::output_within;
use crate::state::registry;
use crate::tracker::scan::{own_commands, parent_and_start};
use crate::window_select::xdotool;
use regex::Regex;
use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::process::Command;
use std::time::Duration;

const EXTENSION: &str = "org.gnome.shell.extensions.MonitorWindowHotkeys";
const EXTENSION_PATH: &str = "/org/gnome/shell/extensions/monitor_window_hotkeys";
/// The extension has only these places; more windows start again at the first.
const TILES: [&str; 4] = ["TileLeftHalf", "TileRightHalf", "TileTopHalf", "TileBottomHalf"];

/// The terminal of one agent.
#[derive(Clone, Debug, PartialEq)]
pub struct Terminal {
    pub window_id: String,
    pub tmux_name: String,
    pub kind: String,
    pub codex_instance: String,
}

/// List the terminals that show an agent, also the minimized ones.
///
/// Parameters: root - tracker state directory.
/// Returns: one terminal per session, in the order of the window list.
pub fn list(root: &Path) -> Vec<Terminal> {
    let Some(windows) = xdotool(&["search", "--class", "kitty"]) else { return Vec::new() };
    let commands = own_commands();
    let mut children: HashMap<i32, Vec<i32>> = HashMap::new();
    for id in commands.keys() {
        children.entry(parent_and_start(*id).0).or_default().push(*id);
    }
    let name = Regex::new("acc-([a-z0-9_]+)-([0-9a-f]{6,})").expect("the pattern is constant");
    let accounts = accounts(root);
    let mut seen = HashSet::new();
    let found = windows.lines().map(str::trim).filter(|window| !window.is_empty()).filter_map(|window| {
        let owner = xdotool(&["getwindowpid", window])?.trim().parse().ok()?;
        let (session, kind) = session(owner, &commands, &children, &name)?;
        // One window can be listed twice, once for its frame.
        seen.insert(session.clone()).then(|| Terminal {
            window_id: window.to_string(),
            codex_instance: accounts.get(&session).cloned().unwrap_or_default(),
            tmux_name: session,
            kind,
        })
    });
    found.collect()
}

/// Find the agent session that a terminal shows.
///
/// Parameters: owner - process of the terminal; commands - words of each process;
///     children - child processes by parent; name - pattern of a session name.
/// Returns: the session name and the agent kind, or None for another terminal.
fn session(owner: i32, commands: &HashMap<i32, Vec<String>>, children: &HashMap<i32, Vec<i32>>, name: &Regex) -> Option<(String, String)> {
    let (mut pending, mut seen) = (vec![owner], HashSet::new());
    while let Some(process) = pending.pop() {
        if !seen.insert(process) {
            continue;
        }
        let command = commands.get(&process).map(|words| words.join(" ")).unwrap_or_default();
        // Only tmux attaches to a session. Another command may just mention its name.
        if let Some(found) = command.contains("tmux").then(|| name.captures(&command)).flatten() {
            return Some((found[0].to_string(), found[1].to_string()));
        }
        pending.extend(children.get(&process).into_iter().flatten());
    }
    None
}

/// Read which Codex account each session uses.
///
/// Parameters: root - tracker state directory.
/// Returns: account numbers by session name.
fn accounts(root: &Path) -> HashMap<String, String> {
    let sessions = registry::sessions(root).unwrap_or_else(|error| {
        eprintln!("Cannot read the sessions: {error}");
        Default::default()
    });
    let account = |row: &serde_json::Value| {
        let text = |value: &serde_json::Value| Some(value.as_str()?.trim().to_string()).filter(|text| !text.is_empty());
        Some((text(row.get("tmux_name")?)?, text(row.get("launch_env")?.get("ACC_CODEX_INSTANCE")?)?))
    };
    sessions.values().filter_map(account).collect()
}

/// Minimize a window.
///
/// Parameters: window - X11 window ID.
/// Returns: whether it worked.
pub fn minimize(window: &str) -> bool {
    xdotool(&["windowminimize", window]).is_some()
}

/// Show a minimized window again and wait until it has the focus.
///
/// Parameters: window - X11 window ID.
/// Returns: whether it worked.
pub fn restore(window: &str) -> bool {
    // Tiling needs a window that is already on the screen.
    xdotool(&["windowmap", window]).is_some() && xdotool(&["windowactivate", "--sync", window]).is_some()
}

/// Place windows on the halves of the screen.
///
/// Parameters: windows - X11 window IDs in the wanted order.
/// Returns: None.
pub fn tile(windows: &[String]) {
    for (window, place) in windows.iter().zip(TILES.iter().cycle()) {
        // The extension moves the window that has the focus.
        if xdotool(&["windowactivate", "--sync", window]).is_none() {
            continue;
        }
        let mut command = Command::new("gdbus");
        command.args(["call", "--session", "--dest", EXTENSION, "--object-path", EXTENSION_PATH]);
        command.args(["--method", &format!("{EXTENSION}.{place}")]);
        if let Err(error) = output_within(&mut command, Duration::from_secs(5)) {
            eprintln!("Cannot tile window {window}: {error}");
        }
    }
}
