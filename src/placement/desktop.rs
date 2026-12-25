//! Moves terminal windows to their workspace, monitor and tile without activating them.

use super::{TILES, monitor, tile, workspace};
use crate::process::output_within;
use crate::pytext::strip;
use serde::Deserialize;
use std::process::{Command, Stdio};
use std::time::Duration;

const HOTKEYS_BUS: &str = "org.gnome.shell.extensions.MonitorWindowHotkeys";
const HOTKEYS_PATH: &str = "/org/gnome/shell/extensions/monitor_window_hotkeys";
const TILING_BUS: &str = "org.gnome.shell.extensions.AutomaticWindowTiling";
const TILING_PATH: &str = "/org/gnome/shell/extensions/automatic_window_tiling";
const CALL_WAIT: Duration = Duration::from_secs(5);
/// Longest wait of `xdotool search --sync` for a terminal that is still starting.
const SEARCH_WAIT: Duration = Duration::from_secs(20);
const RESCAN_DELAY: Duration = Duration::from_millis(500);
const ATTEMPTS: usize = 10;

/// Runs desktop commands; tests replace it.
pub trait Desktop {
    /// Run one command.
    ///
    /// Parameters: words - program and arguments; wait - longest run time.
    /// Returns: its output, or nothing when it is missing, fails or takes too long.
    fn run(&mut self, words: &[&str], wait: Duration) -> Option<String>;

    /// Wait before the next scan.
    ///
    /// Parameters: none.
    /// Returns: None.
    fn pause(&mut self);
}

/// The real desktop.
pub struct System;

impl Desktop for System {
    fn run(&mut self, words: &[&str], wait: Duration) -> Option<String> {
        let output = output_within(Command::new(words[0]).args(&words[1..]), wait);
        if let Err(error) = &output {
            eprintln!("WARNING desktop command failed command={}: {error}", words.join(" "));
        }
        output.ok().map(|bytes| String::from_utf8_lossy(&bytes).into_owned())
    }

    fn pause(&mut self) {
        std::thread::sleep(RESCAN_DELAY);
    }
}

/// Windows to place, and where.
#[derive(Clone, Debug, Default, Deserialize, PartialEq)]
#[serde(default)]
pub struct Job {
    /// Owner of the windows; zero when `window` names one.
    pub pid: u32,
    /// One known window.
    pub window: String,
    pub workspace: Option<i64>,
    pub monitor: Option<i64>,
    pub tile: Option<String>,
    /// The caller polls and arranges the windows itself: do not wait for them or tile their group.
    pub restoring: bool,
    /// Include minimized windows.
    pub include_minimized: bool,
}

/// Outcome of a job.
#[derive(Debug, Default, PartialEq, serde::Serialize)]
pub struct Outcome {
    pub placed: bool,
    /// Windows that reached the requested place.
    pub ready: Vec<String>,
}

/// List the windows a job names.
///
/// Parameters: desktop - command runner; job - windows to place.
/// Returns: window IDs, empty when none is mapped.
fn windows(desktop: &mut dyn Desktop, job: &Job) -> Vec<String> {
    let window = strip(&job.window);
    if !window.is_empty() {
        return vec![window.to_owned()];
    }
    let pid = job.pid.to_string();
    let mut words = vec!["xdotool", "search"];
    if !job.restoring {
        words.push("--sync");
    }
    if !job.include_minimized {
        words.push("--onlyvisible");
    }
    words.extend(["--pid", &pid]);
    let wait = if job.restoring { Duration::from_secs(2) } else { SEARCH_WAIT };
    let found = desktop.run(&words, wait).unwrap_or_default();
    found.lines().map(strip).filter(|line| !line.is_empty()).map(str::to_owned).collect()
}

/// Send a window to a workspace and check that it arrived.
///
/// Parameters: desktop - command runner; window - window ID; workspace - number from 1.
/// Returns: true when the window reports the workspace.
fn move_to_workspace(desktop: &mut dyn Desktop, window: &str, workspace: i64) -> bool {
    let target = (workspace - 1).to_string();
    desktop.run(&["xdotool", "set_desktop_for_window", window, &target], CALL_WAIT).is_some()
        && desktop
            .run(&["xdotool", "get_desktop_for_window", window], CALL_WAIT)
            .is_some_and(|found| strip(&found) == target)
}

/// Move windows until two scans in a row find the same settled set.
///
/// Kitty can show a short-lived window before its real one, so one move may miss.
///
/// Parameters: desktop - command runner; job - windows to place; workspace - number from 1.
/// Returns: the last windows found, and whether they settled.
fn settle(desktop: &mut dyn Desktop, job: &Job, workspace: i64) -> (Vec<String>, bool) {
    let mut settled: Option<Vec<String>> = None;
    let mut found = Vec::new();
    for attempt in 0..ATTEMPTS {
        if attempt > 0 {
            desktop.pause();
        }
        found = windows(desktop, job);
        let moved = found.iter().all(|window| move_to_workspace(desktop, window, workspace));
        let verified = moved && !found.is_empty();
        if verified && settled.as_ref() == Some(&found) {
            return (found, true);
        }
        settled = verified.then(|| found.clone());
    }
    eprintln!("WARNING terminal workspace placement unverified workspace={workspace} windows={found:?}");
    (found, false)
}

/// Call one action of the monitor hotkeys extension without activating the window.
///
/// Parameters: desktop - command runner; window - window ID; action - extension method.
/// Returns: true when the extension accepted it.
fn hotkey(desktop: &mut dyn Desktop, window: &str, action: &str) -> bool {
    let method = format!("{HOTKEYS_BUS}.PerformWindowAction");
    let words = ["gdbus", "call", "--session", "--dest", HOTKEYS_BUS, "--object-path", HOTKEYS_PATH];
    desktop.run(&[&words[..], &["--method", &method, window, action]].concat(), CALL_WAIT).is_some()
}

/// Arrange a new window with others of its application.
///
/// Parameters: desktop - command runner; window - window ID.
/// Returns: true when the tiling extension accepted it.
fn tile_group(desktop: &mut dyn Desktop, window: &str) -> bool {
    let method = format!("{TILING_BUS}.TileWindowGroup");
    let words = ["gdbus", "call", "--session", "--dest", TILING_BUS, "--object-path", TILING_PATH];
    desktop.run(&[&words[..], &["--method", &method, window]].concat(), CALL_WAIT).is_some()
}

/// Place a job's windows: workspace first, then monitor, then tile.
///
/// Parameters: desktop - command runner; job - windows and their place.
/// Returns: whether any window moved, and the windows that are ready.
pub fn place(desktop: &mut dyn Desktop, job: &Job) -> Outcome {
    let mut outcome = Outcome::default();
    if job.pid == 0 && strip(&job.window).is_empty() {
        return outcome;
    }
    let target = job.workspace.and_then(workspace);
    let screen = job.monitor.and_then(monitor).map(|number| format!("MoveToMonitor{number}"));
    let half = job.tile.as_deref().and_then(tile_method);
    let (found, settled) = match target {
        Some(number) => settle(desktop, job, number),
        None => {
            let mut found = windows(desktop, job);
            for _ in 1..ATTEMPTS {
                if !found.is_empty() {
                    break;
                }
                desktop.pause();
                found = windows(desktop, job);
            }
            (found, false)
        }
    };
    // Only a new terminal joins its application's grid.
    let grid = job.window.is_empty() && !job.restoring;
    let mut placed = 0;
    for window in found {
        let mut moved = settled;
        let mut succeeded = true;
        for action in screen.as_deref().into_iter().chain(half) {
            let accepted = hotkey(desktop, &window, action);
            moved |= accepted;
            succeeded &= accepted;
        }
        let arrived = target.is_none() || settled;
        if grid && arrived {
            moved |= tile_group(desktop, &window);
        }
        placed += usize::from(moved);
        if arrived && succeeded {
            outcome.ready.push(window);
        }
    }
    outcome.placed = placed > 0;
    outcome
}

/// Place a job's windows on the real desktop.
///
/// Parameters: job - windows and their place.
/// Returns: the outcome; nothing is placed without `xdotool`.
pub fn place_now(job: &Job) -> Outcome {
    let folders = std::env::var_os("PATH").unwrap_or_default();
    if !std::env::split_paths(&folders).any(|folder| folder.join("xdotool").is_file()) {
        eprintln!("WARNING terminal placement unavailable: xdotool is missing");
        return Outcome::default();
    }
    place(&mut System, job)
}

/// Name the extension method of a tile.
///
/// Parameters: name - tile name.
/// Returns: the method, or nothing for an unsupported name.
fn tile_method(name: &str) -> Option<&'static str> {
    let name = tile(name)?;
    TILES.iter().find(|(tile, _)| *tile == name).map(|(_, method)| *method)
}

/// Start a detached program that places windows once they are mapped.
///
/// The caller often becomes the agent itself, so the work must survive it.
///
/// Parameters: program - `acc-workspace-placement`; job - windows and their place.
/// Returns: nothing, or why the program did not start.
pub fn schedule(program: &str, job: &Job) -> std::io::Result<()> {
    use std::os::unix::process::CommandExt;
    let mut command = Command::new(program);
    if job.window.is_empty() {
        command.args(["--pid", &job.pid.to_string()]);
    } else {
        command.args(["--window", &job.window]);
    }
    for (option, value) in [("--workspace", job.workspace), ("--monitor", job.monitor)] {
        if let Some(value) = value {
            command.args([option, &value.to_string()]);
        }
    }
    if let Some(half) = &job.tile {
        command.args(["--tile", half]);
    }
    let mut child =
        command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).process_group(0).spawn()?;
    // Collect the exit status, so a long-lived caller keeps no zombie.
    std::thread::spawn(move || child.wait());
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::{HashMap, VecDeque};

    /// Desktop that answers from memory.
    #[derive(Default)]
    struct Fake {
        scans: VecDeque<&'static str>,
        /// Windows that a rival keeps on the first workspace.
        stuck: bool,
        no_extension: bool,
        desktops: HashMap<String, String>,
        calls: Vec<String>,
        pauses: usize,
    }

    impl Desktop for Fake {
        fn run(&mut self, words: &[&str], _wait: Duration) -> Option<String> {
            self.calls.push(words.join(" "));
            match words[1] {
                "search" if self.scans.len() > 1 => self.scans.pop_front().map(str::to_owned),
                "search" => self.scans.front().map(|scan| (*scan).to_owned()),
                "set_desktop_for_window" => {
                    self.desktops.insert(words[2].into(), if self.stuck { "0" } else { words[3] }.into());
                    Some(String::new())
                }
                "get_desktop_for_window" => self.desktops.get(words[2]).map(|desktop| format!("{desktop}\n")),
                _ => (!self.no_extension).then(String::new),
            }
        }

        fn pause(&mut self) {
            self.pauses += 1;
        }
    }

    /// Workspace, monitor and tile are applied in that order, without activation.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn places_in_order() {
        let mut desktop = Fake { scans: ["808\n"].into(), ..Fake::default() };
        let job = Job { pid: 7, workspace: Some(3), monitor: Some(2), tile: Some("top".into()), ..Job::default() };
        assert_eq!(place(&mut desktop, &job), Outcome { placed: true, ready: vec!["808".into()] });
        assert_eq!(desktop.calls[0], "xdotool search --sync --onlyvisible --pid 7");
        assert_eq!(desktop.calls[1], "xdotool set_desktop_for_window 808 2");
        let tail: Vec<_> = desktop.calls.iter().rev().take(3).map(|call| call.rsplit(' ').next().unwrap()).collect();
        assert_eq!(tail, ["808", "TileTopHalf", "MoveToMonitor2"]);
        assert!(!desktop.calls.iter().any(|call| call.contains("windowactivate")));
    }

    /// A late window keeps the scan going until two scans agree.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn waits_for_a_settled_window_set() {
        let mut desktop = Fake { scans: ["101", "101\n202", "101\n202"].into(), ..Fake::default() };
        let outcome = place(&mut desktop, &Job { pid: 7, workspace: Some(4), ..Job::default() });
        assert_eq!(outcome.ready, ["101", "202"]);
        assert_eq!(desktop.pauses, 2);
        assert!(desktop.calls.iter().any(|call| call.ends_with("TileWindowGroup 101")));
    }

    /// A window that never arrives is reported, and is not tiled.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn gives_up_on_a_stuck_window() {
        let mut desktop = Fake { scans: ["303"].into(), stuck: true, ..Fake::default() };
        assert_eq!(place(&mut desktop, &Job { pid: 7, workspace: Some(5), ..Job::default() }), Outcome::default());
        assert_eq!(desktop.pauses, ATTEMPTS - 1);
        assert!(!desktop.calls.iter().any(|call| call.starts_with("gdbus")));
    }

    /// A known window is placed without a search; a failing extension is reported.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn places_one_known_window() {
        let mut desktop = Fake { no_extension: true, ..Fake::default() };
        let job = Job { window: "0x2a".into(), monitor: Some(2), ..Job::default() };
        assert_eq!(place(&mut desktop, &job), Outcome::default());
        assert_eq!(desktop.calls.len(), 1);
        assert!(desktop.calls[0].ends_with("PerformWindowAction 0x2a MoveToMonitor2"));
        assert_eq!(place(&mut desktop, &Job::default()), Outcome::default());
    }

    /// Startup finds minimized windows and leaves the grid alone.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn startup_accepts_minimized_windows() {
        let mut desktop = Fake { scans: ["321"].into(), ..Fake::default() };
        let job = Job { pid: 987, monitor: Some(2), restoring: true, include_minimized: true, ..Job::default() };
        assert_eq!(place(&mut desktop, &job).ready, ["321"]);
        assert_eq!(desktop.calls[0], "xdotool search --pid 987");
        assert_eq!(desktop.calls.len(), 2);
    }
}
