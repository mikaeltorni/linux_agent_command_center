//! Reads the primary monitor and the terminal this process runs in.

use super::desktop::{Desktop, System};
use crate::pytext::strip;
use regex::Regex;
use std::sync::LazyLock;
use std::time::Duration;

/// A logical monitor in Mutter's reply: x, y, scale, transform, primary, then its connectors.
static LOGICAL: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"\(-?\d+,\s*-?\d+,\s*[\d.]+,\s*(?:uint32\s+)?\d+,\s*(true|false),\s*\[\(").expect("valid pattern")
});

/// Find the primary monitor in Mutter's reply.
///
/// Parameters: reply - `GetCurrentState` output of `gdbus`.
/// Returns: its number from 1, or nothing when it is unknown.
fn primary(reply: &str) -> Option<i64> {
    let index = LOGICAL.captures_iter(reply).position(|found| &found[1] == "true")?;
    super::monitor(index as i64 + 1)
}

/// Ask GNOME for the primary monitor.
///
/// Parameters: none.
/// Returns: its number from 1, or nothing when it is unknown.
pub fn monitor() -> Option<i64> {
    let words = [
        "gdbus", "call", "--session", "--dest", "org.gnome.Mutter.DisplayConfig", "--object-path",
        "/org/gnome/Mutter/DisplayConfig", "--method", "org.gnome.Mutter.DisplayConfig.GetCurrentState",
    ];
    primary(&System.run(&words, Duration::from_secs(3))?)
}

/// Name the terminal window this process runs in.
///
/// `WINDOWID` is exact; the focused window is the fallback for terminals that do not set it.
///
/// Parameters: none.
/// Returns: the window ID, or an empty text.
pub fn window() -> String {
    let own = std::env::var("WINDOWID").unwrap_or_default();
    if !strip(&own).is_empty() {
        return strip(&own).to_owned();
    }
    let active = System.run(&["xdotool", "getactivewindow"], Duration::from_secs(5)).unwrap_or_default();
    strip(&active).to_owned()
}

/// Read the class that GNOME matches with desktop icons.
///
/// Parameters: reply - `xprop` output for `WM_CLASS`.
/// Returns: the last quoted name, or an empty text.
fn class(reply: &str) -> String {
    let mut quoted = reply.split('"').skip(1).step_by(2).collect::<Vec<_>>();
    // An odd number of quotes leaves an unfinished name.
    if reply.matches('"').count() % 2 == 1 {
        quoted.pop();
    }
    quoted.last().map_or_else(String::new, |name| (*name).to_owned())
}

/// Read the window class of the terminal this process runs in.
///
/// Parameters: none.
/// Returns: the class, or an empty text.
pub fn window_class() -> String {
    let window = window();
    if window.is_empty() {
        return window;
    }
    let words = ["xprop", "-id", &window, "WM_CLASS"];
    class(&System.run(&words, Duration::from_secs(5)).unwrap_or_default())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The primary flag selects the monitor, in Mutter's order.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_the_primary_monitor() {
        let reply = "[(0, 0, 1.0, uint32 0, false, [('DP-1', 'a')], {}), (-1920, 0, 1.0, 0, true, [('DP-2', 'b')], {})]";
        assert_eq!(primary(reply), Some(2));
        assert_eq!(primary("(uint32 3, [])"), None);
    }

    /// The second class name is used, and a failed read gives nothing.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_the_window_class() {
        assert_eq!(class("WM_CLASS(STRING) = \"kitty\", \"kitty-claude\"\n"), "kitty-claude");
        assert_eq!(class("WM_CLASS:  not found."), "");
    }
}
