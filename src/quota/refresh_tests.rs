//! Which accounts `acc s` starts, and how long it waits first.

use super::*;
use serde_json::{json, Value};
use std::cell::RefCell;

const NOW: f64 = 1_790_000_000.0;

/// Two windows with their use and reset times, measured from `NOW`.
///
/// Parameters: short - five-hour window; week - weekly window.
/// Returns: the published windows.
fn windows(short: (f64, f64), week: (f64, f64)) -> Value {
    eprintln!("short={short:?} week={week:?}");
    let window = |label: &str, (used, reset): (f64, f64)| json!({"label": label, "used_percent": used, "resets_at": NOW + reset});
    let result = json!([window("5h", short), window("week", week)]);
    eprintln!("result={result}");
    result
}

/// One account as a terminal showed it.
///
/// Parameters: id - account; at - time after `NOW`; windows - its windows.
/// Returns: the published entry.
fn pane(id: i64, at: f64, windows: Value) -> Value {
    eprintln!("id={id} at={at} windows={windows}");
    let result = json!({"id": id, "home": format!("/account-{id}"), "observed_at": NOW + at, "source": "tmux_pane", "windows": windows});
    eprintln!("result={result}");
    result
}

/// One account as Codex reported it.
///
/// Parameters: id - account; at - time after `NOW`; windows - its windows.
/// Returns: the published entry.
fn exact(id: i64, at: f64, windows: Value) -> Value {
    eprintln!("id={id} at={at} windows={windows}");
    let home = format!("/account-{id}");
    let result = json!({"id": id, "home": home, "timer_home": home, "timer_observed_at": NOW + at, "timer_windows": windows});
    eprintln!("result={result}");
    result
}

/// Run the probes with published readings and a fake clock.
///
/// Parameters: count - number of accounts; steps - readings after each wait; broken - account whose probe fails.
/// Returns: success, the waits in seconds with the accounts started before each, and all started accounts.
fn run(count: i64, steps: &[(f64, Vec<Value>)], broken: i64) -> (bool, Vec<(u64, Vec<i64>)>, Vec<i64>) {
    eprintln!("count={count} steps={steps:?} broken={broken}");
    let root = std::env::temp_dir().join(format!("acc-refresh-{}-{:?}", std::process::id(), std::thread::current().id()));
    std::fs::create_dir_all(&root).unwrap();
    std::fs::write(root.join("settings.json"), r#"{"codex_weekly_floor_percent": 0}"#).unwrap();
    let mut tracker = Tracker::from_env();
    tracker.root = root.clone();
    tracker.log = crate::tracker::log::Log::at(root.join("events.log"));
    let worker = Worker::new(tracker, "tracker".into(), root.clone());
    let accounts: Vec<_> = (1..=count).map(|id| Account { id, home: format!("/account-{id}") }).collect();
    let started = RefCell::new(Vec::new());
    let mut waits = Vec::new();
    let mut readings = steps.iter();
    let done = probe_accounts(&worker, &accounts, |account| {
        started.borrow_mut().push(account.id);
        account.id != broken
    }, |wait| {
        if !wait.is_zero() {
            waits.push((wait.as_secs(), started.borrow().clone()));
        }
        let (at, rows) = readings.next().expect("an unexpected wait");
        let Value::Object(status) = json!({"clis": {"codex": {"instances": rows}}}) else { unreachable!() };
        (status, NOW + at)
    });
    std::fs::remove_dir_all(root).unwrap();
    let result = (done, waits, started.into_inner());
    eprintln!("result={result:?}");
    result
}

const HOUR: f64 = 3600.0;
const FULL: (f64, f64) = (0.0, 5.0 * HOUR);
const FULL_WEEK: (f64, f64) = (0.0, 168.0 * HOUR);
const USED: (f64, f64) = (30.0, 100.0 * HOUR);

/// Ended windows start at once, also when another probe fails.
///
/// Parameters: none.
/// Returns: None.
#[test]
fn ended_windows_start_without_waiting() {
    eprintln!("parameters=none");
    let ended = |id| pane(id, 0.0, windows((10.0, -1.0), USED));
    let steps = [(0.0, vec![ended(1), ended(2), ended(3)])];
    assert_eq!(run(3, &steps, 0), (true, vec![], vec![1, 2, 3]));
    assert_eq!(run(3, &steps, 2), (false, vec![], vec![1, 2, 3]));
    eprintln!("None");
}

/// Running windows are left alone; full ones start only when their reset moved.
///
/// Parameters: none.
/// Returns: None.
#[test]
fn full_windows_start_after_a_second_reading() {
    eprintln!("parameters=none");
    let moved = (0.0, 5.0 * HOUR + 190.0);
    let first = vec![
        pane(1, 0.0, windows((10.0, HOUR), USED)),
        pane(2, 0.0, windows((10.0, HOUR), FULL_WEEK)),
        pane(3, 0.0, windows((0.0, -1.0), USED)),
    ];
    let later = vec![pane(2, 190.0, windows((10.0, HOUR), (0.0, 168.0 * HOUR + 190.0)))];
    assert_eq!(run(3, &[(0.0, first), (190.0, later)], 0), (true, vec![(190, vec![3])], vec![3, 2]));
    for (second, expected) in [(FULL, vec![]), (moved, vec![1])] {
        let steps = [(0.0, vec![pane(1, 0.0, windows(FULL, USED))]), (190.0, vec![pane(1, 190.0, windows(second, USED))])];
        assert_eq!(run(1, &steps, 0), (true, vec![(190, vec![])], expected));
    }
    eprintln!("None");
}

/// Readings that cannot be trusted start nothing and fail the command.
///
/// Parameters: none.
/// Returns: None.
#[test]
fn unverified_accounts_are_deferred() {
    eprintln!("parameters=none");
    let full = || windows(FULL, FULL_WEEK);
    let mut foreign = pane(1, 0.0, full());
    foreign["home"] = json!("/different");
    let mut partial = pane(1, 0.0, full());
    partial["windows"].as_array_mut().unwrap().pop();
    let mut invalid = pane(1, 0.0, full());
    invalid["windows"][0]["used_percent"] = json!("bad");
    let mut duplicate = pane(1, 0.0, full());
    let short = duplicate["windows"][0].clone();
    duplicate["windows"].as_array_mut().unwrap().push(short);
    let expired = pane(1, -20.0, windows((0.0, -10.0), FULL_WEEK));
    let cases = [vec![duplicate], vec![expired], vec![], vec![pane(1, -400.0, full())], vec![foreign], vec![partial], vec![invalid], vec![pane(1, 0.0, full()), pane(1, 0.0, full())]];
    for rows in cases {
        assert_eq!(run(1, &[(0.0, rows.clone())], 0), (false, vec![], vec![]), "{rows:?}");
    }
    let mut changed = pane(1, 190.0, windows((0.0, 5.0 * HOUR + 190.0), (0.0, 168.0 * HOUR + 190.0)));
    changed["source"] = json!("codex_sessions");
    for second in [changed, pane(1, 0.0, full())] {
        let steps = [(0.0, vec![pane(1, 0.0, full())]), (190.0, vec![second.clone()])];
        assert_eq!(run(1, &steps, 0), (false, vec![(190, vec![])], vec![]), "{second:?}");
    }
    eprintln!("None");
}

/// Codex's own readings settle sooner, and do not wait for rounded ones.
///
/// Parameters: none.
/// Returns: None.
#[test]
fn precise_accounts_start_before_rounded_ones() {
    eprintln!("parameters=none");
    let after = |at: f64| windows((0.0, 5.0 * HOUR + at), USED);
    let steps = [
        (0.0, vec![exact(1, 0.0, after(0.0)), pane(2, 0.0, after(0.0))]),
        (50.0, vec![exact(1, 50.0, after(50.0)), pane(2, 0.0, after(0.0))]),
        (200.0, vec![exact(1, 50.0, after(50.0)), pane(2, 200.0, after(200.0))]),
    ];
    assert_eq!(run(2, &steps, 0), (true, vec![(50, vec![]), (140, vec![1])], vec![1, 2]));
    let drift = |id, by| exact(id, 50.0, windows((0.0, 5.0 * HOUR + 19.0 + by), USED));
    let first = |id| exact(id, 0.0, windows((0.0, 5.0 * HOUR + 19.0), USED));
    let steps = [(0.0, vec![first(1), first(2)]), (50.0, vec![drift(1, 33.0), drift(2, 2.0)])];
    assert_eq!(run(2, &steps, 0), (true, vec![(50, vec![])], vec![1]));
    let steps = [(0.0, vec![first(1)]), (50.0, vec![drift(1, 10.0)])];
    assert_eq!(run(1, &steps, 0), (false, vec![(50, vec![])], vec![]), "a small drift proves nothing");
    eprintln!("None");
}

/// A window that Codex reports without a reset time was never started.
///
/// Parameters: none.
/// Returns: None.
#[test]
fn a_window_without_reset_starts_at_once() {
    eprintln!("parameters=none");
    let mut row = pane(1, 0.0, windows((0.0, 10_000.0), (20.0, 100_000.0)));
    row["error"] = json!("old rollout unavailable");
    row["stale"] = json!(true);
    row["timer_home"] = json!("/account-1");
    row["timer_observed_at"] = json!(NOW);
    row["timer_windows"] = windows((0.0, 0.0), (20.0, 100_000.0));
    row["timer_windows"][0]["resets_at"] = Value::Null;
    assert_eq!(run(1, &[(0.0, vec![row.clone()])], 0), (true, vec![], vec![1]));
    let mut other = row.clone();
    other["timer_home"] = json!("/another-account");
    let mut old = row.clone();
    old["timer_observed_at"] = json!(NOW - 400.0);
    let mut unset = row;
    unset["timer_windows"][0].as_object_mut().unwrap().remove("resets_at");
    for row in [other, old, unset] {
        assert_eq!(run(1, &[(0.0, vec![row.clone()])], 0), (false, vec![], vec![]), "{row:?}");
    }
    eprintln!("None");
}
