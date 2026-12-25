//! Start idle Antigravity quota windows.

use super::ledger::Ledger;
use super::windows::is_true;
use super::{occupancy, random_name, status, variable};
use crate::clock;
use crate::state::home_dir;
use crate::tracker::{flag, rows, text, Object, Tracker};
use serde_json::Value;
use std::fs::{self, DirBuilder};
use std::io;
use std::os::unix::fs::DirBuilderExt;
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};

/// A cheap model of each quota group, with the group's windows and their lengths in seconds.
const MODELS: [(&str, [(&str, f64); 2]); 2] = [
    ("gemini-4-hydrogen-low", [("5h", 18_000.0), ("week", 604_800.0)]),
    ("claude-sonnet-5-5-low", [("Claude/GPT 5h", 18_000.0), ("Claude/GPT week", 604_800.0)]),
];
/// Seconds a new agent needs before its silence means that it is idle.
const SETTLE_SECONDS: f64 = 60.0;
const AGENT: &str = "---\nname: quota-probe\ndescription: Quota probe\nmainAgent: true\nsubagent: false\ntools: []\nskills: []\n---\n";
const SCRIPT: &str = "probe_home=$1; shift\ntrap 'rm -rf -- \"$probe_home\"' EXIT\ntimeout --kill-after=5s 60 \"$@\"\n";

/// Probe each quota group that has an idle window while no Antigravity agent works.
/// Parameters: tracker - files and log; now - epoch seconds.
/// Returns: nothing, or the reason the check could not run.
pub fn check(tracker: &Tracker, now: f64) -> io::Result<()> {
    let status = status();
    let Some(entry) = status.get("clis").and_then(|clis| clis.get("antigravity")).and_then(Value::as_object) else { return Ok(()) };
    let idle: Vec<&str> = MODELS.iter().filter(|(_, windows)| has_idle_window(entry, windows, now)).map(|(model, _)| *model).collect();
    if idle.is_empty() || is_working(tracker, now)? {
        return Ok(());
    }
    let mut ledger = Ledger::open(&tracker.root, "antigravity-rate-limit-attempts")?;
    for model in idle {
        if ledger.is_due(model, now) {
            ledger.record(model, now)?;
            if let Err(error) = start(model) {
                tracker.log.add(&format!("Antigravity quota probe failed to start: {error}"));
            }
        }
    }
    Ok(())
}

/// Find an idle window in the published quota.
/// Parameters: entry - published Antigravity quota; windows - labels and lengths; now - epoch seconds.
/// Returns: true when a window has ended or was never started.
pub fn has_idle_window(entry: &Object, windows: &[(&str, f64)], now: f64) -> bool {
    let current = text(entry, "source") == "antigravity_usage" && is_true(entry, "enabled") && is_true(entry, "available") && !flag(entry, "stale") && !flag(entry, "error");
    let Some(at) = entry.get("observed_at").and_then(Value::as_f64).filter(|at| current && (0.0..=180.0).contains(&(now - at))) else { return false };
    entry.get("windows").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object).any(|window| {
        let Some((_, length)) = windows.iter().find(|(label, _)| *label == text(window, "label")) else { return false };
        let full = window.get("used_percent").and_then(Value::as_f64) == Some(0.0);
        match window.get("resets_at") {
            None | Some(Value::Null) => full,
            // An unused window reports a reset one full length away.
            Some(reset) => reset.as_f64().is_some_and(|reset| reset <= now || (full && (reset - at - length).abs() <= 90.0)),
        }
    })
}

/// Tell whether an open Antigravity session may be working.
/// Parameters: tracker - tracker files; now - epoch seconds.
/// Returns: false only when each open session is known to be idle, or a registry error.
fn is_working(tracker: &Tracker, now: f64) -> io::Result<bool> {
    let sessions = occupancy::live_sessions(tracker, "antigravity")?;
    let state = occupancy::live_table(tracker);
    Ok(sessions.iter().any(|env| {
        let feature = env.as_ref().and_then(|env| env.get("ACC_FEATURE_KEY")).filter(|key| !key.is_empty());
        let agent = rows(&state, "agents").filter(|(_, agent)| text(agent, "kind") == "antigravity" && feature.is_some_and(|key| key == text(agent, "feature_key"))).last();
        !agent.is_some_and(|(_, agent)| {
            let settled = clock::parse_iso(text(agent, "started_at")).is_some_and(|at| now - at as f64 / 1e6 >= SETTLE_SECONDS);
            agent.get("active_turn") == Some(&Value::Bool(false)) && (flag(agent, "active_completed_at") || settled)
        })
    }))
}

/// Start a probe in a private home that removes itself.
/// Parameters: model - model to ask.
/// Returns: nothing, also when Antigravity is not installed, or a start error.
fn start(model: &str) -> io::Result<()> {
    let program = home_dir().join(".local/share/linux_codex_claude_code_setup/antigravity/agy");
    eprintln!("antigravity::start model={model} installed={}", program.is_file());
    if !program.is_file() {
        return Ok(());
    }
    let home = Path::new("/tmp").join(format!("acc-antigravity-probe-{}", random_name()?));
    DirBuilder::new().mode(0o700).create(&home)?;
    let agent = home.join(".gemini/config/agents/quota-probe");
    let started = fs::create_dir_all(&agent).and_then(|()| fs::write(agent.join("agent.md"), AGENT)).and_then(|()| command(model, &program, &home).spawn());
    let mut child = started.inspect_err(|_| {
        let _ = fs::remove_dir_all(&home);
    })?;
    // Collect the exit status, so that a long-running worker leaves no zombie.
    std::thread::spawn(move || child.wait());
    Ok(())
}

/// Build the probe command.
/// Parameters: model - model to ask; program - Antigravity; home - private home.
/// Returns: the command, detached and with a minimal environment.
fn command(model: &str, program: &Path, home: &Path) -> Command {
    // SAFETY: getuid cannot fail.
    let runtime = variable("XDG_RUNTIME_DIR").unwrap_or_else(|| format!("/run/user/{}", unsafe { libc::getuid() }));
    let bus = variable("DBUS_SESSION_BUS_ADDRESS").unwrap_or_else(|| format!("unix:path={runtime}/bus"));
    let mut command = Command::new("/bin/sh");
    command.args(["-c", SCRIPT, "acc-antigravity-probe"]).arg(home).arg(program);
    command.args(["--agent", "quota-probe", "--model", model, "--sandbox", "--disable-slash-commands"]);
    command.args(["--print-timeout", "45s", "--output-format", "json", "-p", "Say OK."]);
    command.env_clear().env("HOME", home).env("PATH", "/bin:/usr/bin").env("XDG_RUNTIME_DIR", runtime).env("DBUS_SESSION_BUS_ADDRESS", bus);
    command.env("AGY_CLI_DISABLE_AUTO_UPDATE", "true");
    for (name, folder) in [("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"), ("XDG_STATE_HOME", ".local/state"), ("XDG_CACHE_HOME", ".cache")] {
        command.env(name, home.join(folder));
    }
    command.envs(["DISPLAY", "WAYLAND_DISPLAY", "LANG", "USER"].iter().filter_map(|name| Some((name, std::env::var_os(name)?))));
    command.current_dir(home).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY: setsid is async-signal-safe and touches no memory of this process.
    unsafe {
        command.pre_exec(|| {
            libc::setsid();
            Ok(())
        });
    }
    command
}
