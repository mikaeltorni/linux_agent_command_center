//! Send one small request with a Codex account, in a tmux session that closes itself.

use super::accounts::{resolve, Account};
use super::{random_name, Worker};
use std::fs::{self, DirBuilder};
use std::io;
use std::os::unix::fs::{symlink, DirBuilderExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const PROMPT: &str = "Do not think. Say nothing.";
const SECONDS: u32 = 60;
/// Lines of scrollback that every ACC session keeps.
const HISTORY: &str = "2147483647";

/// Start a probe and log the outcome.
/// Parameters: worker - program, directory and log; account - account to use.
/// Returns: whether the probe started.
pub fn start(worker: &Worker, account: &Account) -> bool {
    eprintln!("worker={:?} account={}", worker.directory, account.id);
    let result = private_home(account).and_then(|home| {
        launch(worker, account, &home).inspect_err(|_| {
            let _ = fs::remove_dir_all(&home);
        })
    });
    let started = result.is_ok();
    worker.tracker.log.add(&match result {
        Ok(session) => format!("rate-limit probe spawned instance={} tmux={session} cleanup_seconds={SECONDS}", account.id),
        Err(error) => format!("rate-limit probe failed instance={} error={error}", account.id),
    });
    eprintln!("result={started}");
    started
}

/// Create a Codex home that holds the login of an account and none of its settings.
/// Parameters: account - account to use.
/// Returns: the directory, or an error when the account is not logged in.
fn private_home(account: &Account) -> io::Result<PathBuf> {
    let login = resolve(&account.home).join("auth.json").canonicalize()?;
    let home = std::env::temp_dir().join(format!("acc-codex-home-{}", random_name()?));
    DirBuilder::new().mode(0o700).create(&home)?;
    let filled = symlink(login, home.join("auth.json")).and_then(|()| fs::write(home.join("probe-instructions.txt"), "No tools."));
    filled.inspect_err(|_| {
        let _ = fs::remove_dir_all(&home);
    })?;
    Ok(home)
}

/// Open the tmux session and schedule its end.
/// Parameters: worker - program and directory; account - account to use; home - private Codex home.
/// Returns: the session name, or an error after closing what was opened.
fn launch(worker: &Worker, account: &Account, home: &Path) -> io::Result<String> {
    let session = format!("acc-ratelimit-{}-{}", account.id, random_name()?);
    let home = home.to_string_lossy();
    let words = [
        "env",
        &format!("ACC_CODEX_INSTANCE={}", account.id),
        "ACC_RATE_LIMIT_PROBE=1",
        &format!("ACC_RATE_LIMIT_CODEX_HOME={home}"),
        "ACC_SESSION_RUN=1",
        "ACC_SKIP_TRACKER=1",
        "ATTS_SUPPRESS_ANNOUNCEMENTS=1",
        &worker.program,
        "ca",
        "-ng",
        "-nn",
        "-6",
        "-l",
        PROMPT,
    ];
    let command = words.map(quote).join(" ");
    let directory = worker.directory.to_string_lossy();
    tmux(&[
        "set-option", "-g", "history-limit", HISTORY, ";", "new-session", "-d", "-s", &session, "-c", &directory, "bash", "-lc", &command, ";", "set-option", "-t", &session, "history-limit", HISTORY,
    ])?;
    let end = format!("sleep {SECONDS}; tmux kill-session -t {session}; rm -rf -- {}", quote(&home));
    if let Err(error) = tmux(&["run-shell", "-b", &end]) {
        let _ = tmux(&["kill-session", "-t", &session]);
        return Err(error);
    }
    Ok(session)
}

/// Run a tmux command.
/// Parameters: arguments - tmux command.
/// Returns: nothing, or an error when it fails.
fn tmux(arguments: &[&str]) -> io::Result<()> {
    eprintln!("probe::tmux arguments={}", arguments.len());
    let status = Command::new("tmux").args(arguments).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status()?;
    if status.success() { Ok(()) } else { Err(io::Error::other(format!("tmux {status}"))) }
}

/// Quote a word for the shell.
/// Parameters: word - text to pass unchanged.
/// Returns: the quoted text.
fn quote(word: &str) -> String {
    format!("'{}'", word.replace('\'', r#"'"'"'"#))
}
