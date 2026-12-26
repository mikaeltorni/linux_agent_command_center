//! Runs the dedicated Chrome profile that is signed in to Mistral.
use super::api::{quote, range, tokens, usage_url, ORIGIN};
use super::Failure;
use crate::state::home_dir;
use crate::token_usage::Days;
use std::fs::{self, DirBuilder, File, Permissions, TryLockError};
use std::io::{self, Read};
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

const PROFILE: &str = ".local/share/agent-command-center/vibe-chrome";
const PROGRAMS: [&str; 4] = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"];
const TIMEOUT: Duration = Duration::from_secs(45);
const PAUSE: Duration = Duration::from_millis(50);

/// Chrome with the profile reserved. Dropping it releases the profile.
struct Session {
    program: PathBuf,
    profile: PathBuf,
    _lock: File,
}

impl Session {
    /// Reserve the profile.
    /// Parameters: login - create the profile for a first login.
    /// Returns: the session. `NotFound` asks for a login, `WouldBlock` means that the profile is in use.
    fn open(login: bool) -> io::Result<Self> {
        let profile = home_dir().join(PROFILE);
        let program = find_program().ok_or_else(|| io::Error::other("Install Google Chrome or Chromium to read Vibe usage"))?;
        if login {
            DirBuilder::new().recursive(true).mode(0o700).create(&profile)?;
            fs::set_permissions(&profile, Permissions::from_mode(0o700))?;
        } else if !profile.join("Default").is_dir() {
            return Err(io::Error::new(io::ErrorKind::NotFound, "Run acc vibe-login to connect Mistral"));
        }
        let lock = File::options().append(true).create(true).open(profile.join(".acc-lock"))?;
        match lock.try_lock() {
            Ok(()) => Ok(Self { program, profile, _lock: lock }),
            Err(TryLockError::WouldBlock) => {
                Err(io::Error::new(io::ErrorKind::WouldBlock, "Vibe Chrome is busy. Retry after the login or refresh finishes."))
            }
            Err(TryLockError::Error(error)) => Err(error),
        }
    }

    /// Prepare Chrome with the profile.
    /// Parameters: self - session.
    /// Returns: the command without a page.
    fn command(&self) -> Command {
        let mut command = Command::new(&self.program);
        command
            .arg(format!("--user-data-dir={}", self.profile.display()))
            .args(["--no-first-run", "--no-default-browser-check", "--disable-background-mode"]);
        command
    }

    /// Load a page without a window.
    /// Parameters: self - session; url - address.
    /// Returns: the HTML of the page, or an error when Chrome fails or takes too long.
    fn page(&self, url: &str) -> io::Result<String> {
        let mut child = self
            .command()
            .args(["--headless=new", "--disable-gpu", "--dump-dom", url])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|error| io::Error::other(format!("scrape failed: {error}")))?;
        let (sender, receiver) = mpsc::channel();
        if let Some(mut output) = child.stdout.take() {
            // A long page would fill the pipe and stop Chrome.
            std::thread::spawn(move || {
                let mut page = Vec::new();
                let result = output.read_to_end(&mut page).map(|_| String::from_utf8_lossy(&page).into_owned());
                let _ = sender.send(result);
            });
        }
        let started = Instant::now();
        let late = || io::Error::other(format!("scrape failed: Chrome took more than {} seconds", TIMEOUT.as_secs()));
        let status = loop {
            if let Some(status) = child.try_wait()? {
                break status;
            }
            if started.elapsed() >= TIMEOUT {
                child.kill()?;
                child.wait()?;
                return Err(late());
            }
            std::thread::sleep(PAUSE);
        };
        if !status.success() {
            let code = status.code().map_or_else(|| status.to_string(), |code| code.to_string());
            return Err(io::Error::other(format!("chrome exited {code}")));
        }
        receiver.recv_timeout(TIMEOUT.saturating_sub(started.elapsed()).max(PAUSE)).map_err(|_| late())?
    }
}

/// Find Chrome or Chromium.
/// Parameters: none; reads PATH.
/// Returns: the first program that can be run.
fn find_program() -> Option<PathBuf> {
    let folders: Vec<PathBuf> = std::env::split_paths(&std::env::var_os("PATH")?).collect();
    let runs = |path: &PathBuf| fs::metadata(path).is_ok_and(|data| data.is_file() && data.permissions().mode() & 0o111 != 0);
    PROGRAMS.iter().find_map(|name| folders.iter().map(|folder| folder.join(name)).find(runs))
}

/// Open the usage page and wait until the user closes the window.
/// Parameters: workspace - workspace ID.
/// Returns: nothing, or an error when Chrome cannot run.
pub fn sign_in(workspace: &str) -> io::Result<()> {
    let session = Session::open(true)?;
    println!("Sign in to Mistral, wait for workspace usage to load, then close the Vibe Chrome window.");
    let url = format!("{ORIGIN}/organization/workspaces/{}/usage?view=costs", quote(workspace));
    let status = session.command().arg("--new-window").arg(url).status()?;
    if status.success() { Ok(()) } else { Err(io::Error::other(format!("Chrome ended with {status}"))) }
}

/// Read the tokens of the last days.
/// Parameters: workspace - workspace ID; days - local days before today; now - epoch seconds.
/// Returns: tokens by local day, or why they cannot be read.
pub fn fetch(workspace: &str, days: i64, now: f64) -> Result<Days, Failure> {
    if std::env::var_os("PYTEST_CURRENT_TEST").is_some_and(|test| !test.is_empty()) {
        return Err(Failure::Other("scraping disabled under pytest".into()));
    }
    let session = Session::open(false).map_err(|error| match error.kind() {
        io::ErrorKind::WouldBlock => Failure::Busy(error.to_string()),
        io::ErrorKind::NotFound => Failure::Login(error.to_string()),
        _ => Failure::Other(format!("scrape failed: {error}")),
    })?;
    let range = range(days, now);
    let read = |granularity| {
        let page = session.page(&usage_url(workspace, &range, granularity)).map_err(|error| Failure::Other(error.to_string()))?;
        tokens(&page)
    };
    if days > 31 {
        return read("week");
    }
    match read("day") {
        // Some ranges are refused by day. Longer steps still come with a time for each hour.
        Err(Failure::Login(error) | Failure::Other(error)) if error.to_lowercase().contains("granularity") => read("week"),
        result => result,
    }
}
