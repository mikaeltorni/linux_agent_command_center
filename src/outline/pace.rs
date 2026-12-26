//! Decides how often the outlines are updated, and pauses while GNOME Shell restarts.

use std::process::Command;
use std::time::Duration;

const IDLE: f64 = 1.0 / 30.0;
/// Full speed lasts this long after the last movement.
const MOVING: f64 = 0.5;
/// GNOME Shell needs this long after it is back.
const SETTLE: f64 = 5.0;

/// Update speed.
pub struct Pace<T> {
    full: f64,
    last: Option<(T, f64)>,
}

impl<T: PartialEq> Pace<T> {
    /// Start at full speed.
    ///
    /// Parameters: full - shortest time between updates in seconds.
    /// Returns: the pace.
    pub fn new(full: f64) -> Self {
        Self { full, last: None }
    }

    /// Note what an update saw.
    ///
    /// Parameters: self - pace; seen - positions; now - steady seconds.
    /// Returns: None.
    pub fn seen(&mut self, seen: T, now: f64) {
        if self.last.as_ref().is_none_or(|(last, _)| *last != seen) {
            self.last = Some((seen, now));
        }
    }

    /// Choose the time until the next update.
    ///
    /// Parameters: self - pace; now - steady seconds; editing - a title is being edited.
    /// Returns: seconds.
    pub fn interval(&self, now: f64, editing: bool) -> f64 {
        let moving = self.last.as_ref().is_none_or(|(_, at)| now - at < MOVING);
        if moving || editing { self.full } else { self.full.max(IDLE) }
    }
}

/// Pause while the window manager is away.
#[derive(Default)]
pub struct ShellPause {
    known: bool,
    pub active: bool,
    since: Option<f64>,
}

impl ShellPause {
    /// Note whether the window manager runs.
    ///
    /// Parameters: self - pause; ready - it runs; now - steady seconds.
    /// Returns: true while nothing may be drawn.
    pub fn update(&mut self, ready: bool, now: f64) -> bool {
        if ready {
            self.known = true;
            let since = *self.since.get_or_insert(now);
            self.active &= now - since < SETTLE;
        } else {
            self.active = self.known;
            self.since = None;
        }
        self.active
    }
}

/// Read the refresh time of the fastest monitor.
///
/// Parameters: none.
/// Returns: seconds, 1/60 when unknown.
pub fn refresh_seconds() -> f64 {
    let text = crate::process::output_within(Command::new("xrandr").arg("--current"), Duration::from_secs(2)).unwrap_or_default();
    1.0 / fastest(&String::from_utf8_lossy(&text)).clamp(30.0, 144.0)
}

/// Find the highest active refresh rate.
///
/// Parameters: text - output of `xrandr`.
/// Returns: the rate, 60 when none is active.
fn fastest(text: &str) -> f64 {
    let before_mark = |piece: &str| piece.trim_end().rsplit(char::is_whitespace).next()?.parse().ok();
    let pieces = text.split('*').collect::<Vec<_>>();
    let rates = pieces.iter().take(pieces.len().saturating_sub(1)).filter_map(|piece| before_mark(piece));
    rates.reduce(f64::max).filter(|rate| *rate > 0.0).unwrap_or(60.0)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Movement and editing need full speed.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn slows_down_at_rest() {
        let mut pace = Pace::new(0.01);
        assert_eq!(pace.interval(0.0, false), 0.01);
        pace.seen(1, 0.0);
        pace.seen(1, 0.4);
        assert_eq!((pace.interval(0.49, false), pace.interval(0.5, false), pace.interval(0.5, true)), (0.01, IDLE, 0.01));
        pace.seen(2, 1.0);
        assert_eq!(pace.interval(1.4, false), 0.01);
    }

    /// The pause ends five seconds after the window manager is back.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn waits_for_the_shell() {
        let mut pause = ShellPause::default();
        // Without any window manager the outlines still work.
        assert!(!pause.update(false, 0.0));
        assert!(!pause.update(true, 1.0));
        assert!(pause.update(false, 2.0));
        assert!(pause.update(true, 3.0));
        assert!(pause.update(false, 4.0));
        assert!(pause.update(true, 5.0));
        assert!(pause.update(true, 9.9));
        assert!(!pause.update(true, 10.0));
    }

    /// The marked rates count.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_the_refresh_rate() {
        assert_eq!(fastest("  1920x1080  60.00*+ 144.00\n  2560x1440  59.95 + 119.98*\n"), 119.98);
        assert_eq!(fastest("none"), 60.0);
    }
}
