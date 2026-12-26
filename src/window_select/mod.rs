//! Finds and focuses the numbered agent terminals of the outline helper.
//!
//! The helper publishes the numbers it paints. Shortcuts read that file, so
//! they always reach the terminal whose badge shows the number.

pub mod grid;
pub mod index;
pub mod unviewed;

use crate::process::output_within;
use crate::pytext::strip;
use index::Window;
use std::process::Command;
use std::time::Duration;

const XDOTOOL_TIMEOUT: Duration = Duration::from_secs(5);

/// Run xdotool.
///
/// Parameters: arguments - its command and options.
/// Returns: its output, or None when it is missing or fails.
pub(crate) fn xdotool(arguments: &[&str]) -> Option<String> {
    match output_within(Command::new("xdotool").args(arguments), XDOTOOL_TIMEOUT) {
        Ok(output) => Some(String::from_utf8_lossy(&output).into_owned()),
        Err(error) => {
            eprintln!("xdotool {} failed: {error}", arguments[0]);
            None
        }
    }
}

/// Read the current workspace.
///
/// Parameters: none.
/// Returns: its number from 0, or None when it is unknown.
pub fn current_desktop() -> Option<i64> {
    strip(&xdotool(&["get_desktop"])?).parse().ok()
}

/// Read the focused window.
///
/// Parameters: none.
/// Returns: its X11 ID, or None when nothing is focused.
pub fn active_window() -> Option<i64> {
    strip(&xdotool(&["getactivewindow"])?).parse().ok()
}

/// Give a terminal the keyboard and wait until it has it.
///
/// Parameters: window - terminal.
/// Returns: whether it worked.
pub fn focus(window: &Window) -> bool {
    eprintln!("window_select::focus number={} window={}", window.number, window.id);
    xdotool(&["windowactivate", "--sync", &window.id.to_string()]).is_some()
}

/// Move the pointer to the middle of a terminal.
///
/// Parameters: window - terminal.
/// Returns: whether it worked; false without a usable size.
pub fn center_pointer(window: &Window) -> bool {
    let area = window.area;
    if area.width <= 0 || area.height <= 0 {
        eprintln!("window_select::center_pointer window={} has no size", window.id);
        return false;
    }
    let (x, y) = (area.x + area.width / 2, area.y + area.height / 2);
    xdotool(&["mousemove", "--sync", &x.to_string(), &y.to_string()]).is_some()
}
