//! Start idle quota windows, so that their reset clock runs before they are needed.

pub mod accounts;
pub mod antigravity;
pub mod ledger;
pub mod occupancy;
pub mod probe;
pub mod refresh;
pub mod rollout;
pub mod windows;

pub use accounts::weekly_floor;
use crate::clock;
use crate::state::home_dir;
use crate::tracker::scan::own_commands;
use crate::tracker::{read_or_empty, Object, Tracker};
use std::collections::HashMap;
use std::io;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use windows::{Sample, State};

/// What one worker remembers between two checks.
pub struct Worker {
    pub tracker: Tracker,
    /// Tracker program that starts the Codex probe.
    pub program: String,
    /// Empty directory the probes run in.
    pub directory: PathBuf,
    samples: HashMap<i64, Sample>,
}

impl Worker {
    /// Prepare a worker that has seen nothing yet.
    /// Parameters: tracker - files and log; program - tracker program; directory - where probes run.
    /// Returns: the worker.
    pub fn new(tracker: Tracker, program: String, directory: PathBuf) -> Worker {
        eprintln!("Worker::new program={program} directory={}", directory.display());
        Worker { tracker, program, directory, samples: HashMap::new() }
    }

    /// Probe each Codex account that has an idle window and no agent at work.
    /// Parameters: now - epoch seconds.
    /// Returns: nothing, or the reason the check could not run.
    pub fn check_codex(&mut self, now: f64) -> io::Result<()> {
        let mut ledger = ledger::Ledger::open(&self.tracker.root, "auto-rate-limit-attempts")?;
        let status = status();
        let restricted = accounts::below_weekly_floor(&self.tracker.root, &status, now);
        let mut commands = None;
        for account in accounts::list(&self.tracker.root) {
            if restricted.contains(&account.id) {
                continue;
            }
            let sample = windows::sample(&status, &account, now);
            let prior = self.samples.remove(&account.id).unwrap_or_default();
            let wanted = sample.values().any(|reading| matches!(reading.state, State::Idle | State::Observe));
            if !wanted || occupancy::account_in_use(&self.tracker, &account, commands.get_or_insert_with(own_commands))? {
                continue;
            }
            let (idle, retained) = windows::compare(prior, sample);
            self.samples.insert(account.id, retained);
            let key = account.id.to_string();
            if idle.is_empty() || !ledger.is_due(&key, now) {
                continue;
            }
            // An agent may have started while the windows were compared.
            if occupancy::account_in_use(&self.tracker, &account, &own_commands())? {
                self.samples.remove(&account.id);
                continue;
            }
            ledger.record(&key, now)?;
            self.tracker.log.add(&format!("automatic Codex probe launching instance={key} idle_windows={}", idle.join(",")));
            probe::start(self, &account);
        }
        Ok(())
    }
}

/// Check the Codex and Antigravity windows one time.
/// Parameters: tracker - files and log; program - tracker program; directory - directory for the probes.
/// Returns: nothing, or the first failure after both checks ran.
pub fn check_once(tracker: &Tracker, program: String, directory: PathBuf) -> io::Result<()> {
    eprintln!("tracker={:?} program={program} directory={directory:?}", tracker.root);
    let now = clock::now_micros() as f64 / 1e6;
    let codex = Worker::new(tracker.clone(), program, directory).check_codex(now);
    let result = codex.and(antigravity::check(tracker, now));
    eprintln!("result={result:?}");
    result
}

/// Read the published quota status of every agent.
/// Parameters: none; reads the environment.
/// Returns: the status, empty when there is none.
pub fn status() -> Object {
    let state = variable("XDG_STATE_HOME").map_or_else(|| home_dir().join(".local/state"), PathBuf::from);
    read_or_empty(&state.join("agentic-cli-status/status.json"))
}

/// Read a setting from the environment.
/// Parameters: name - variable name.
/// Returns: the value, or None when it is unset or empty.
pub fn variable(name: &str) -> Option<String> {
    std::env::var(name).ok().filter(|value| !value.is_empty())
}

/// Ask tmux a question.
/// Parameters: arguments - tmux command.
/// Returns: its output, empty when tmux is missing, fails or hangs.
fn ask_tmux(arguments: &[&str]) -> String {
    let answer = Command::new("timeout").args(["3", "tmux"]).args(arguments).stdin(Stdio::null()).stderr(Stdio::null()).output();
    answer.ok().filter(|answer| answer.status.success()).map(|answer| String::from_utf8_lossy(&answer.stdout).into_owned()).unwrap_or_default()
}

/// Create a random name part.
/// Parameters: none.
/// Returns: 12 hexadecimal digits, or a read error.
fn random_name() -> io::Result<String> {
    let id = std::fs::read_to_string("/proc/sys/kernel/random/uuid")?;
    Ok(id.replace('-', "").chars().take(12).collect())
}
