//! Restore windows after login and temporary monitor loss.
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use std::collections::{HashMap, HashSet};
type Windows = Map<String, Value>;
const SETTLE: f64 = 8.;
const CAPTURE: f64 = 60.;

#[derive(Default, Serialize, Deserialize)]
struct Saved {
    boot: String,
    until: f64,
    monitors: Vec<Value>,
    windows: Windows,
    closed: Vec<Value>,
    pending: Vec<Value>,
}

#[derive(Default, Serialize, Deserialize)]
pub struct Memory {
    saved: Saved,
    last: Option<f64>,
    capture: f64,
    seen: HashMap<String, (Value, f64)>,
    displaced: bool,
    missing: f64,
}

#[derive(Deserialize)]
struct Desktop {
    monitors: Vec<Value>,
    windows: Windows,
}

#[derive(Deserialize)]
pub struct Poll {
    memory: Memory,
    now: f64,
    idle: f64,
    desktop: Option<Desktop>,
    outcomes: Vec<bool>,
}

/// Reject incomplete records before replaying saved placements.
/// Parameters: saved - deserialized position file.
/// Returns: true when every record can be restored.
fn valid(saved: &Saved) -> bool {
    eprintln!("saved=<private positions>");
    let result = saved
        .windows
        .values()
        .chain(&saved.closed)
        .chain(&saved.pending)
        .all(|record| {
            ["key", "title", "workspace", "monitor", "placement"]
                .iter()
                .all(|field| record.get(field).is_some())
        });
    eprintln!("result={result}");
    result
}

/// Preserve pending windows across watcher restarts and queue old windows after reboot.
/// Parameters: text - saved JSON, boot - current boot identity, now - monotonic seconds.
/// Returns: initial memory and whether a new boot must be persisted.
pub fn start(text: &str, boot: String, now: f64) -> (Memory, bool) {
    eprintln!("text=<private positions> boot=<boot identity> now={now}");
    let mut saved = serde_json::from_str::<Saved>(text)
        .ok()
        .filter(valid)
        .unwrap_or_else(|| Saved {
            boot: boot.clone(),
            ..Saved::default()
        });
    let changed = saved.boot != boot;
    if changed {
        saved.boot = boot;
        saved.until = now + 600.;
        saved.pending = std::mem::take(&mut saved.windows)
            .into_iter()
            .map(|(_, record)| record)
            .chain(std::mem::take(&mut saved.closed))
            .chain(saved.pending)
            .collect();
    }
    eprintln!("result=(<private memory>, {changed})");
    (
        Memory {
            saved,
            ..Memory::default()
        },
        changed,
    )
}

/// Measure how long each placement has remained unchanged.
/// Parameters: memory - watcher state, desktop - current layout, now - monotonic seconds.
/// Returns: stationary time by window ID.
fn ages(memory: &mut Memory, desktop: &Desktop, now: f64) -> HashMap<String, f64> {
    eprintln!("memory=<private> desktop=<private> now={now}");
    memory.seen.retain(|id, _| desktop.windows.contains_key(id));
    let mut result = HashMap::new();
    for (id, live) in &desktop.windows {
        let signature = json!([
            desktop.monitors,
            live["key"],
            live["workspace"],
            live["placement"]
        ]);
        let entry = memory
            .seen
            .entry(id.clone())
            .or_insert_with(|| (signature.clone(), now));
        if entry.0 != signature {
            *entry = (signature, now);
        }
        result.insert(id.clone(), now - entry.1);
    }
    eprintln!("result={result:?}");
    result
}

/// Reserve title matches before falling back to application order.
/// Parameters: saved - login queue, desktop - current windows, ages - stationary seconds.
/// Returns: matched IDs and ready record indices.
fn matching(
    saved: &Saved,
    desktop: &Desktop,
    ages: &HashMap<String, f64>,
) -> (HashSet<String>, Vec<(String, usize)>) {
    eprintln!("saved=<private> desktop=<private> ages={ages:?}");
    let mut taken = HashSet::new();
    let mut waiting = HashSet::new();
    let mut ready = Vec::new();
    for title in [true, false] {
        for (id, live) in &desktop.windows {
            if waiting.contains(id)
                || saved
                    .windows
                    .get(id)
                    .is_some_and(|r| r["key"] == live["key"])
            {
                continue;
            }
            if let Some((index, record)) = saved.pending.iter().enumerate().find(|(i, r)| {
                !taken.contains(i)
                    && r["key"] == live["key"]
                    && (!title || r["title"] == live["title"])
            }) {
                taken.insert(index);
                waiting.insert(id.clone());
                if desktop.monitors.contains(&record["monitor"])
                    && ages[id] >= if title { SETTLE } else { 20. }
                {
                    ready.push((id.clone(), index));
                }
            }
        }
    }
    eprintln!("result=({waiting:?},{ready:?})");
    (waiting, ready)
}

/// Wait for unplugged monitors unless active use establishes a new layout.
/// Parameters: memory - watcher state, desktop - visible layout, elapsed - seconds since poll, idle - idle seconds.
/// Returns: whether the layout is safe to capture.
fn complete(memory: &mut Memory, desktop: &Desktop, elapsed: f64, idle: f64) -> bool {
    eprintln!("memory=<private> desktop=<private> elapsed={elapsed} idle={idle}");
    let mut result = memory
        .saved
        .monitors
        .iter()
        .all(|m| desktop.monitors.contains(m));
    if result {
        memory.missing = 0.;
    } else {
        memory.displaced = true;
        if idle < CAPTURE {
            memory.missing += elapsed;
        }
        if memory.missing >= 1800. {
            memory.displaced = false;
            memory.missing = 0.;
            result = true;
        }
    }
    eprintln!("result={result}");
    result
}

/// Find windows shifted by a temporarily missing monitor.
/// Parameters: saved - previous records, desktop - current layout, ages - stationary seconds.
/// Returns: displaced windows and whether any still need to settle.
fn moved(saved: &Saved, desktop: &Desktop, ages: &HashMap<String, f64>) -> (Windows, bool) {
    eprintln!("saved=<private> desktop=<private> ages={ages:?}");
    let mut windows = Windows::new();
    for (id, live) in &desktop.windows {
        if let Some(record) = saved.windows.get(id) {
            if record["key"] == live["key"]
                && (record["workspace"] != live["workspace"]
                    || record["placement"] != live["placement"])
            {
                windows.insert(id.clone(), record.clone());
            }
        }
    }
    let waiting = windows.keys().any(|id| ages[id] < SETTLE);
    eprintln!("result=(<private windows>,{waiting})");
    (windows, waiting)
}

/// Retain windows closed since the previous snapshot during shutdown.
/// Parameters: saved - persisted records, desktop - current layout, waiting - pending login IDs.
/// Returns: None.
fn capture(saved: &mut Saved, desktop: Desktop, waiting: &HashSet<String>) {
    eprintln!("saved=<private> desktop=<private> waiting={waiting:?}");
    saved.closed = saved
        .windows
        .iter()
        .filter(|(id, _)| !desktop.windows.contains_key(*id))
        .map(|(_, r)| r.clone())
        .collect();
    saved.windows = desktop
        .windows
        .into_iter()
        .filter(|(id, _)| !waiting.contains(id))
        .collect();
    saved.monitors = desktop.monitors;
    eprintln!("result=()");
}

/// Advance a poll only after receiving the outcome of each requested placement.
/// Parameters: poll - original memory, sample and completed placement outcomes.
/// Returns: next placement request or updated memory, save flag and poll deadline.
pub fn tick(poll: Poll) -> Value {
    eprintln!("poll=<private desktop>");
    let Poll {
        mut memory,
        now,
        idle,
        desktop,
        outcomes,
    } = poll;
    let elapsed = now - memory.last.replace(now).unwrap_or(now);
    let mut save = false;
    let mut replies = outcomes.into_iter();
    if let Some(desktop) = desktop.filter(|d| !d.monitors.is_empty()) {
        if !memory.saved.pending.is_empty() && now >= memory.saved.until {
            memory.saved.pending.clear();
            save = true;
        }
        let ages = ages(&mut memory, &desktop, now);
        let trusted = complete(&mut memory, &desktop, elapsed, idle);
        let saved = &mut memory.saved;
        let (waiting, ready) = matching(saved, &desktop, &ages);
        if !ready.is_empty() {
            let Some(success) = replies.next() else {
                let place: Windows = ready
                    .iter()
                    .map(|(id, i)| (id.clone(), saved.pending[*i].clone()))
                    .collect();
                eprintln!("result=<login placement>");
                return json!({"place":place});
            };
            if success {
                let mut used = HashSet::new();
                for (id, index) in ready {
                    saved.windows.insert(id, saved.pending[index].clone());
                    used.insert(index);
                }
                saved.pending = std::mem::take(&mut saved.pending)
                    .into_iter()
                    .enumerate()
                    .filter_map(|(i, r)| (!used.contains(&i)).then_some(r))
                    .collect();
                save = true;
            }
        }
        if trusted && memory.displaced {
            let (place, unsettled) = moved(saved, &desktop, &ages);
            memory.displaced = if place.is_empty() {
                false
            } else if unsettled {
                true
            } else if let Some(success) = replies.next() {
                !success
            } else {
                eprintln!("result=<displacement placement>");
                return json!({"place":place});
            };
            memory.capture = now + SETTLE;
        } else if trusted && now >= memory.capture {
            capture(saved, desktop, &waiting);
            save = true;
            memory.capture = now + CAPTURE;
        }
    }
    let next = if memory.displaced || !memory.saved.pending.is_empty() {
        now + 3.
    } else {
        memory.capture.max(now + 3.)
    };
    eprintln!("result=(<private memory>,{save},{next})");
    json!({"memory":memory,"save":save,"next":next})
}
