//! Correct the desktop idle counter when media controls reset it.
use serde::{Deserialize, Serialize};

#[derive(Debug, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Clock {
    captured: Option<f64>,
    previous: Option<f64>,
    offset: f64,
    media: Option<f64>,
    pending: Option<(f64, f64)>,
}

#[derive(Deserialize)]
pub struct Sample {
    clock: Clock,
    now: f64,
    idle: Option<f64>,
    activity: Vec<String>,
    visible: bool,
    sees_input: bool,
}

/// Read a media timestamp from an input notification.
/// Parameters: message - notification text; now - monotonic reception time.
/// Returns: valid occurrence time, if present.
fn media_time(message: &str, now: f64) -> Option<f64> {
    eprintln!("message=<input event> now={now}");
    let result = match message {
        "media" => Some(now),
        _ => message
            .strip_prefix("media:")
            .and_then(|text| text.trim().parse::<f64>().ok())
            .filter(|time| (now - 5.0..=now).contains(time)),
    };
    eprintln!("result={result:?}");
    result
}

/// Match a media notification to the observed reset, allowing for polling jitter.
/// Parameters: media - pending media event; reset - inferred counter reset time.
/// Returns: whether the media key caused this reset.
fn matches_reset(media: Option<f64>, reset: f64) -> bool {
    eprintln!("media={media:?} reset={reset}");
    let result = media.is_some_and(|time| (time - reset).abs() < 0.35);
    eprintln!("result={result}");
    result
}

/// Advance one independent dashboard clock using a single monotonic reading.
/// Parameters: sample - previous clock, X11 milliseconds and observed input.
/// Returns: next clock and idle seconds, absent while waiting for a delayed media event.
pub fn update(sample: Sample) -> (Clock, Option<f64>) {
    eprintln!("sample=<redacted input sample>");
    let Sample {
        mut clock,
        now,
        idle,
        activity,
        visible,
        sees_input,
    } = sample;
    if activity.iter().any(|message| message == "activity") {
        clock = Clock {
            captured: Some(now),
            previous: clock.previous,
            ..Clock::default()
        };
    } else if visible {
        clock.media = activity
            .iter()
            .filter_map(|message| media_time(message, now))
            .max_by(f64::total_cmp)
            .or(clock.media);
    }
    if let Some((saved, reset)) = clock.pending.take() {
        clock.offset = if matches_reset(clock.media.take(), reset) {
            saved
        } else {
            0.0
        };
    }
    let mut seconds = 0.0;
    if let Some(value) = idle {
        if let Some(previous) = clock.previous.replace(value).filter(|last| value < *last) {
            let reset = now - value / 1000.0;
            if matches_reset(clock.media.take(), reset) {
                clock.offset += previous;
            } else if visible && sees_input && activity.is_empty() {
                clock.pending = Some((clock.offset + previous, reset));
                eprintln!("result=({clock:?}, None)");
                return (clock, None);
            } else {
                clock.offset = 0.0;
            }
        }
        seconds = (value + clock.offset) / 1000.0;
    }
    if let Some(captured) = clock.captured {
        seconds = seconds.min(now - captured);
    }
    eprintln!("result=({clock:?}, {seconds})");
    (clock, Some(seconds))
}
