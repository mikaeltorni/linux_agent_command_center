//! Finds the Kitty window that shows each tmux session.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::process::Command;
use std::time::{Duration, Instant};

const WAIT: Duration = Duration::from_secs(2);
const REMEMBER: Duration = Duration::from_secs(10);
/// Address of a Kitty started without its own; it names no single terminal.
pub const SHARED_ADDRESS: &str = "unix:@agent-command-center-kitty";

/// A Kitty window that shows an agent.
#[derive(Clone, Debug, Default, Deserialize, PartialEq, Serialize)]
#[serde(default)]
pub struct Target {
    pub note_id: String,
    pub listen_on: String,
    pub window_id: String,
    /// X11 window, 0 when unknown.
    pub platform_window_id: i64,
    pub kitty_pid: i64,
}

/// Kitty address and window.
type Key = (String, String);

/// Finds windows and remembers their X11 IDs for ten seconds.
#[derive(Default)]
pub struct Finder {
    known: HashMap<Key, (Instant, i64)>,
}

impl Finder {
    /// Find the windows of several terminals.
    ///
    /// Parameters: self - remembered windows; sessions - tmux session by terminal.
    /// Returns: one entry per window that shows a session.
    pub fn find(&mut self, sessions: &BTreeMap<String, String>) -> Vec<Target> {
        self.known.retain(|_, (until, _)| *until > Instant::now());
        let (clients, mut seen, mut result) = (clients(), HashSet::new(), Vec::new());
        for (note, session) in sessions {
            for pid in clients.get(session.trim()).into_iter().flatten() {
                let env = environment(*pid);
                let read = |name: &str| env.get(name).map(|value| value.trim().to_string()).unwrap_or_default();
                let (window_id, mut listen_on) = (read("KITTY_WINDOW_ID"), read("KITTY_LISTEN_ON"));
                if listen_on.is_empty() {
                    listen_on = SHARED_ADDRESS.into();
                }
                if note.trim().is_empty() || window_id.is_empty() || !seen.insert((note, listen_on.clone(), window_id.clone())) {
                    continue;
                }
                let kitty_pid = read("KITTY_PID").parse().unwrap_or(0);
                let platform_window_id = self.window(&listen_on, &window_id, kitty_pid);
                result.push(Target { note_id: note.trim().into(), listen_on, window_id, platform_window_id, kitty_pid });
            }
        }
        result
    }

    /// Find the X11 window of a Kitty window.
    ///
    /// Parameters: self - remembered windows; address - Kitty address; window - Kitty window; pid - Kitty process.
    /// Returns: the X11 window, 0 when unknown.
    fn window(&mut self, address: &str, window: &str, pid: i64) -> i64 {
        let key = (address.to_string(), window.to_string());
        if let Some((_, known)) = self.known.get(&key) {
            return *known;
        }
        let list = output(Command::new("kitty").args(["@", "--to", address, "ls"]));
        let found = platform_window(&serde_json::from_str(&list).unwrap_or_default(), window).or_else(|| {
            let list = if pid > 0 { output(Command::new("xdotool").args(["search", "--pid", &pid.to_string()])) } else { String::new() };
            list.lines().find_map(|line| line.trim().parse().ok())
        });
        if let Some(found) = found {
            self.known.insert(key, (Instant::now() + REMEMBER, found));
        }
        found.unwrap_or(0)
    }
}

/// Run a short command.
///
/// Parameters: command - command.
/// Returns: its output, empty after a failure.
fn output(command: &mut Command) -> String {
    let text = crate::process::output_within(command, WAIT).unwrap_or_default();
    String::from_utf8_lossy(&text).into_owned()
}

/// List the programs attached to tmux sessions.
///
/// Parameters: none.
/// Returns: process IDs by session.
fn clients() -> HashMap<String, Vec<i64>> {
    let list = output(Command::new("tmux").args(["list-clients", "-F", "#{client_session}\t#{client_pid}"]));
    let mut result: HashMap<String, Vec<i64>> = HashMap::new();
    for (session, pid) in list.lines().filter_map(|line| line.rsplit_once('\t')) {
        if let Some(pid) = pid.trim().parse().ok().filter(|_| !session.is_empty()) {
            result.entry(session.into()).or_default().push(pid);
        }
    }
    result
}

/// Read the environment of a process.
///
/// Parameters: pid - process ID.
/// Returns: its variables, none when it is gone or not readable.
pub fn environment(pid: i64) -> HashMap<String, String> {
    let raw = std::fs::read(format!("/proc/{pid}/environ")).unwrap_or_default();
    let text = String::from_utf8_lossy(&raw);
    text.split('\0').filter_map(|item| item.split_once('=')).map(|(name, value)| (name.into(), value.into())).collect()
}

/// Find a window in the list of a Kitty.
///
/// Parameters: list - output of `kitty @ ls`; window - Kitty window.
/// Returns: the X11 window that holds it, else the first one.
fn platform_window(list: &Value, window: &str) -> Option<i64> {
    let rows = list.as_array()?;
    let id = |row: &&Value| row["platform_window_id"].as_i64().filter(|id| *id != 0);
    let holds = |row: &&Value| {
        let tabs = row["tabs"].as_array().into_iter().flatten();
        tabs.flat_map(|tab| tab["windows"].as_array().into_iter().flatten()).any(|own| own["id"].to_string() == window)
    };
    rows.iter().filter(|row| id(row).is_some()).find(holds).as_ref().and_then(id).or_else(|| rows.iter().find_map(|row| id(&row)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// The window that holds the terminal wins.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_the_holding_window() {
        let list = json!([
            { "platform_window_id": 0, "tabs": [{ "windows": [{ "id": 3 }] }] },
            { "platform_window_id": 71, "tabs": [{ "windows": [{ "id": 1 }] }] },
            { "platform_window_id": 72, "tabs": [{ "windows": [{ "id": 2 }] }, { "windows": [{ "id": 3 }] }] },
        ]);
        assert_eq!(platform_window(&list, "3"), Some(72));
        assert_eq!(platform_window(&list, "9"), Some(71));
        assert_eq!(platform_window(&json!([]), "1"), None);
    }
}
