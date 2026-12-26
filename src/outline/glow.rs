//! Decides how strongly a finished terminal glows and how typing dots move.

use std::f64::consts::TAU;

pub type Rgb = [u8; 3];

const BASE: Rgb = [0x22, 0xc5, 0x5e];
const PEAK: Rgb = [72, 255, 128];
const MIN_OPACITY: f64 = 0.4;
const VARIATION: f64 = 0.6;
const PERIOD: f64 = 1.6;
const BRIGHTNESS_FLOOR: f64 = 0.25;
/// How long a focused terminal keeps glowing, and the fade at its end.
const FOCUS_SECONDS: f64 = 8.0;
const FADE_SECONDS: f64 = 2.0;
/// A completion older than this is no news when the helper starts.
const FRESH_SECONDS: f64 = 30.0;
const TYPING_PERIOD: f64 = 1.2;
const TYPING_STAGGER: f64 = 0.2;

/// Round half to even at a number of decimals, as the former helper did.
///
/// Parameters: value - number; scale - power of ten.
/// Returns: the rounded number.
fn rounded(value: f64, scale: f64) -> f64 {
    (value * scale).round_ties_even() / scale
}

/// Swing between 0 and 1.
///
/// Parameters: part - share of a period.
/// Returns: 0 at whole periods and 1 halfway.
fn wave(part: f64) -> f64 {
    (1.0 - (TAU * part).cos()) / 2.0
}

/// Glow state of one terminal.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct ReadyGlow {
    /// Last completion that was offered.
    pub seen: String,
    pub started: Option<f64>,
    /// The completion waits to be shown.
    pub pending: bool,
    pub focus_started: Option<f64>,
}

impl ReadyGlow {
    /// Take note of the current completion.
    ///
    /// Parameters: self - state; completion - its ISO time, empty while working; wall - Unix time.
    /// Returns: None.
    pub fn offer(&mut self, completion: &str, wall: f64) {
        if completion.is_empty() {
            self.pending |= self.started.is_some();
            self.started = None;
        } else if completion != self.seen {
            let age = crate::clock::parse_iso(completion).map(|at| wall - at as f64 / 1e6);
            let pending = age.is_some_and(|age| (-1.0..FRESH_SECONDS).contains(&age));
            *self = Self { seen: completion.to_string(), pending, ..Self::default() };
        }
    }

    /// Read the strength of the glow.
    ///
    /// Parameters: self - state; completion - as for `offer`; focused - terminal has the focus;
    /// now - monotonic seconds; wall - Unix time.
    /// Returns: strength from 0 to 1, or nothing without a glow.
    pub fn sample(&mut self, completion: &str, focused: bool, now: f64, wall: f64) -> Option<f64> {
        self.offer(completion, wall);
        if focused {
            let active = self.pending || self.started.is_some();
            let ended = completion.is_empty() && self.focus_started.is_none();
            self.pending = false;
            self.started = None;
            if ended {
                return None;
            }
            if active {
                self.focus_started = Some(now);
            }
            let elapsed = now - self.focus_started?;
            if elapsed >= FOCUS_SECONDS {
                self.focus_started = None;
                return None;
            }
            let fade = ((FOCUS_SECONDS - elapsed) / FADE_SECONDS).clamp(0.0, 1.0);
            return Some(rounded((MIN_OPACITY + VARIATION * wave(elapsed / PERIOD)) * fade, 100.0));
        }
        self.focus_started = None;
        if completion.is_empty() {
            return None;
        }
        if std::mem::take(&mut self.pending) {
            self.started = Some(now);
        }
        let elapsed = now - self.started?;
        Some(rounded(MIN_OPACITY + VARIATION * wave(elapsed / PERIOD), 100.0))
    }
}

/// Color each pixel row of a glowing border.
///
/// Parameters: strength - glow from 0 to 1; thickness - rows.
/// Returns: colors from the outer row inwards.
pub fn profile(strength: f64, thickness: u32) -> Vec<Rgb> {
    let strength = strength.clamp(0.0, 1.0);
    let brightness = BRIGHTNESS_FLOOR + (1.0 - BRIGHTNESS_FLOOR) * strength;
    let width = f64::from(thickness.max(1));
    let row = |depth: u32| {
        let inward = f64::from(depth.saturating_sub(1)) / (width - 2.0).max(1.0);
        let alpha = (strength * (1.0 - inward).powf(1.5)).clamp(0.0, 1.0);
        std::array::from_fn(|at| {
            let (base, peak) = (f64::from(BASE[at]), f64::from(PEAK[at]));
            ((base + (peak - base) * alpha).round_ties_even() * brightness).round_ties_even() as u8
        })
    };
    (0..thickness.max(1)).map(row).collect()
}

/// Place the three typing dots.
///
/// Parameters: now - monotonic seconds.
/// Returns: lift and brightness of each dot, from 0 to 1.
pub fn typing_dots(now: f64) -> [(f64, f64); 3] {
    std::array::from_fn(|index| {
        let phase = (now + 0.15 - index as f64 * TYPING_STAGGER).rem_euclid(TYPING_PERIOD) / TYPING_PERIOD;
        let lift = if phase < 0.55 { wave(phase / 0.55) } else { 0.0 };
        (rounded(lift, 1000.0), rounded(0.38 + 0.62 * lift, 1000.0))
    })
}
