//! Decide whether a returning display needs layout or window restoration.
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, BTreeSet};

type Monitor = Vec<String>;
type Frame = (i64, i64, i64, i64, f64, i64);
#[derive(Deserialize)]
struct Layout {
    serial: Option<u64>,
    connected: BTreeSet<Monitor>,
    active: BTreeSet<Monitor>,
    primary: BTreeSet<Monitor>,
    mode: i64,
    usable: bool,
    positions: Vec<(Monitor, Frame)>,
}

#[derive(Deserialize, Serialize, Default)]
#[serde(default)]
struct Retry {
    attempts: u8,
    next: f64,
    restored: Option<u64>,
}

#[derive(Deserialize)]
pub struct Sample {
    saved: Option<Layout>,
    current: Option<Layout>,
    retry: Retry,
    windows: bool,
    stable: bool,
    now: Option<f64>,
    limit: Option<f64>,
    deadline: Option<f64>,
    settle: f64,
    success: bool,
}

/// Check the coordinate system and detect accidental mirroring of previously distinct displays.
/// Parameters: saved - standby layout, current - latest display state.
/// Returns: complete desktop and whether to reapply the display configuration.
fn compare(saved: &Layout, current: &Layout) -> (bool, bool) {
    eprintln!("saved=<layout> current=<layout>");
    let original: BTreeMap<_, _> = saved.positions.iter().cloned().collect();
    let live: BTreeMap<_, _> = current.positions.iter().cloned().collect();
    let before: BTreeSet<_> = live
        .keys()
        .filter_map(|id| original.get(id))
        .map(|f| (f.0, f.1))
        .collect();
    let after: BTreeSet<_> = live.values().map(|f| (f.0, f.1)).collect();
    let same = saved.connected == current.connected && saved.mode == current.mode;
    let complete = same && current.usable && saved.primary == current.primary && original == live;
    let restore = same
        && current.active.is_subset(&saved.active)
        && (current.active != saved.active || after.len() < before.len());
    eprintln!("result=({complete},{restore})");
    (complete, restore)
}

/// Evaluate one observation or timed recovery poll, acknowledging successful moves only.
/// Parameters: sample - display states, retry history, timing and window helper outcome.
/// Returns: retry state, invalidation flag, pending flag, requested action and deadline.
pub fn advance(sample: Sample) -> impl Serialize {
    eprintln!("sample=<private display state>");
    let Sample {
        saved,
        current,
        mut retry,
        windows,
        stable,
        now,
        limit,
        mut deadline,
        settle,
        success,
    } = sample;
    let mut serial = saved.as_ref().and_then(|s| s.serial);
    let mut invalidate = false;
    let mut action = "wait";
    if let (Some(saved), Some(current)) = (&saved, &current) {
        let (complete, restore) = compare(saved, current);
        invalidate = windows && !complete && (serial.is_some() || retry.restored.is_some());
        if invalidate {
            serial = None;
            retry.restored = None;
        }
        if let (Some(now), Some(limit)) = (now, limit) {
            let extended = Some(limit.min(now + settle));
            if !complete {
                deadline = extended;
            }
            if stable && restore {
                if retry.attempts < 6 && now >= retry.next {
                    retry.attempts += 1;
                    retry.next = now + 5.;
                    action = "layout";
                }
            } else if stable
                && windows
                && complete
                && serial != current.serial
                && retry.restored != current.serial
            {
                if success {
                    retry.restored = current.serial;
                    deadline = extended;
                } else {
                    action = "windows";
                }
            }
        }
    }
    let pending = windows
        && current
            .as_ref()
            .is_none_or(|c| c.serial != serial && c.serial != retry.restored);
    eprintln!(
        "result=(attempts={},next={},restored={:?},{invalidate},{pending},{action},{deadline:?})",
        retry.attempts, retry.next, retry.restored
    );
    (retry, invalidate, pending, action, deadline)
}
