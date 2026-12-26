//! The `acc s` command: refresh the published quotas, then start every idle Codex window.

use super::accounts::{below_weekly_floor, Account};
use super::windows::{self, Reading, Sample, State};
use super::{accounts, probe, status, Worker};
use crate::{clock, process::output_within};
use crate::state::find_program;
use crate::tracker::{Object, Tracker};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

/// Windows that must be known before an account needs no probe.
const REQUIRED: [&str; 2] = ["5h", "week"];
/// Wait before Codex's own readings are compared.
const PRECISE_WAIT: u64 = 50;
/// Wait before readings with rounded reset times are compared.
const ROUNDED_WAIT: u64 = 190;

/// What happened to one account.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Outcome {
    Started,
    Skipped,
    Failed,
    /// A second reading must tell whether a window is running.
    Pending,
}

/// Refresh the quotas and start idle windows from the current Git project.
///
/// Parameters: tracker - files and log; program - tracker program that starts Codex.
/// Returns: 0 on success, 1 for a failed refresh or probe, 2 outside a Git project.
pub fn start(tracker: &Tracker, program: String) -> u8 {
    eprintln!("tracker={:?} program={program}", tracker.root);
    let directory = std::env::current_dir().unwrap_or_default();
    let Some(project) = git_root(&directory) else {
        let message = format!(
            "refusing to launch outside a git repository path={}; cd into the project checkout or worktree first",
            directory.display()
        );
        tracker.log.add(&message);
        eprintln!("agent-command-center: {message}");
        eprintln!("result=2");
        return 2;
    };
    let polled = poll(tracker);
    let worker = Worker::new(tracker.clone(), program, project);
    let accounts = accounts::list(&tracker.root);
    let started = probe_accounts(&worker, &accounts, |account| probe::start(&worker, account), |wait| {
        if !wait.is_zero() {
            eprintln!("Checking full Codex reset windows before starting probes ({} seconds).", wait.as_secs());
            std::thread::sleep(wait);
            poll(tracker);
        }
        (status(), clock::now_micros() as f64 / 1e6)
    });
    let result = u8::from(!(polled && started));
    tracker.log.add(&format!("rate-limit refresh complete probes_ok={started} all_harness_poll_ok={polled} status={result}"));
    eprintln!("result={result}");
    result
}

/// Find the Git checkout of a directory.
///
/// Parameters: directory - directory inside the checkout.
/// Returns: its top folder, or None outside a checkout.
pub fn git_root(directory: &Path) -> Option<PathBuf> {
    eprintln!("directory={directory:?}");
    let mut command = Command::new("git");
    command.args(["rev-parse", "--show-toplevel"]).current_dir(directory);
    let result = output_within(&mut command, Duration::from_secs(10)).ok()
        .and_then(|bytes| String::from_utf8(bytes).ok())
        .filter(|path| !path.trim().is_empty())
        .map(|path| PathBuf::from(path.trim_end_matches('\n')));
    eprintln!("result={result:?}");
    result
}

/// Ask the status program to read every quota once, without opening terminals.
///
/// Parameters: tracker - event log.
/// Returns: whether it succeeded.
fn poll(tracker: &Tracker) -> bool {
    eprintln!("tracker={:?}", tracker.root);
    let Some(poller) = find_program("agentic-cli-status") else {
        tracker.log.add("rate-limit all-harness poll refresh failed reason=poller-missing");
        eprintln!("result=false");
        return false;
    };
    let mut command = Command::new(&poller);
    command.args(["--once", "--no-tmux-refresh"]);
    let (done, detail) = match output_within(&mut command, Duration::from_secs(180)) {
        Ok(_) => (true, "status=0".to_string()),
        Err(error) => (false, format!("error={error}")),
    };
    let word = if done { "complete" } else { "failed" };
    tracker.log.add(&format!("rate-limit all-harness poll refresh {word} {detail}"));
    eprintln!("result={done}");
    done
}

/// Start a probe for every account whose windows are not already running.
///
/// Parameters: worker - files and log; accounts - registered accounts; launch - starts one probe;
/// observe - waits, then reads the published quota and the time.
/// Returns: whether no account failed.
fn probe_accounts(
    worker: &Worker,
    accounts: &[Account],
    launch: impl Fn(&Account) -> bool,
    mut observe: impl FnMut(Duration) -> (Object, f64),
) -> bool {
    eprintln!("worker={:?} accounts=<redacted> launch=<callback> observe=<callback>", worker.directory);
    let (status, now) = observe(Duration::ZERO);
    let restricted = below_weekly_floor(&worker.tracker.root, &status, now);
    let mut outcomes = Vec::new();
    let (mut precise, mut rounded) = (Vec::new(), Vec::new());
    for account in accounts {
        if restricted.contains(&account.id) {
            outcomes.push(Outcome::Skipped);
            continue;
        }
        let first = windows::sample(&status, account, now);
        match act(worker, account, states(&first, None), &launch) {
            Outcome::Pending if first.values().all(|reading| reading.state != State::Observe || reading.is_precise()) => {
                precise.push((account, first));
            }
            Outcome::Pending => rounded.push((account, first)),
            outcome => outcomes.push(outcome),
        }
    }
    let rest = if precise.is_empty() { ROUNDED_WAIT } else { ROUNDED_WAIT - PRECISE_WAIT };
    for (wait, group) in [(PRECISE_WAIT, precise), (rest, rounded)] {
        if group.is_empty() {
            continue;
        }
        let (status, now) = observe(Duration::from_secs(wait));
        for (account, first) in group {
            let second = windows::sample(&status, account, now);
            outcomes.push(match act(worker, account, states(&first, Some(&second)), &launch) {
                Outcome::Pending => Outcome::Failed,
                outcome => outcome,
            });
        }
    }
    let count = |wanted| outcomes.iter().filter(|outcome| **outcome == wanted).count();
    let failed = count(Outcome::Failed);
    worker.tracker.log.add(&format!(
        "rate-limit probe launch complete requested={} started={} skipped={} failed={failed}",
        accounts.len(),
        count(Outcome::Started),
        count(Outcome::Skipped)
    ));
    eprintln!("result={}", failed == 0);
    failed == 0
}

/// Judge the required windows of an account.
///
/// Parameters: first - first reading; second - later reading for undecided windows, if any.
/// Returns: one state for each required window.
fn states(first: &Sample, second: Option<&Sample>) -> [State; 2] {
    eprintln!("first={first:?} second={second:?}");
    let result = REQUIRED.map(|label| match (first.get(label), second) {
        (None, _) => State::Unknown,
        (Some(reading), Some(second)) if reading.state == State::Observe => {
            second.get(label).map_or(State::Unknown, |later: &Reading| match later.state {
                State::Observe => windows::settle(reading, later),
                known => known,
            })
        }
        (Some(reading), _) => reading.state,
    });
    eprintln!("result={result:?}");
    result
}

/// Start, skip or defer one account.
///
/// Parameters: worker - event log; account - account to use; states - its windows; launch - starts one probe.
/// Returns: what happened.
fn act(worker: &Worker, account: &Account, states: [State; 2], launch: impl Fn(&Account) -> bool) -> Outcome {
    eprintln!("worker={:?} account={} states={states:?} launch=<callback>", worker.directory, account.id);
    let id = account.id;
    let result = if states.contains(&State::Idle) || states.contains(&State::EndedWithUsage) {
        if launch(account) { Outcome::Started } else { Outcome::Failed }
    } else if states.contains(&State::Unknown) {
        worker.tracker.log.add(&format!("rate-limit probe deferred instance={id} reason=unverified-windows"));
        eprintln!("Codex instance {id}: rate-limit windows unavailable; probe deferred.");
        Outcome::Failed
    } else if states.contains(&State::Observe) {
        Outcome::Pending
    } else {
        worker.tracker.log.add(&format!("rate-limit probe skipped instance={id} reason=both-windows-rolling"));
        Outcome::Skipped
    };
    eprintln!("result={result:?}");
    result
}

#[cfg(test)]
#[path = "refresh_tests.rs"]
mod tests;
