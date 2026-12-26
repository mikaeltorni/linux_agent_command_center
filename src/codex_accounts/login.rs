//! The terminal that waits for Enter and then signs one account in.

use super::registry::{loose, resolve};
use super::{INSTANCE_ENV, PRIMARY};
use crate::state::{home_dir, store};
use serde_json::{json, Value};
use std::fs::{self, File, TryLockError};
use std::io::{self, BufRead, Write};
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

/// Time a new terminal gets before another request may open one.
const OPENING: Duration = Duration::from_secs(30);
/// Time the result stays readable.
const READING: Duration = Duration::from_secs(3);

/// Name a file of one account's login.
/// Parameters: root - tracker state directory; id - account number; kind - `lock` or `opening`.
/// Returns: its path.
fn file(root: &Path, id: i64, kind: &str) -> PathBuf {
    root.join("codex-login").join(format!("instance-{id}.{kind}"))
}

/// Take a login lock.
/// Parameters: path - lock file; wait - wait for its present owner.
/// Returns: the held lock, or None when another process has it.
fn take(path: &Path, wait: bool) -> io::Result<Option<File>> {
    if wait {
        return store::lock(path).map(Some);
    }
    fs::create_dir_all(path.parent().unwrap_or(Path::new(".")))?;
    let file = File::options().append(true).create(true).open(path)?;
    match file.try_lock() {
        Ok(()) => Ok(Some(file)),
        Err(TryLockError::WouldBlock) => Ok(None),
        Err(TryLockError::Error(error)) => Err(error),
    }
}

/// Reserve the login terminal of an account.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: the row, with `open` true when a terminal is already there.
pub fn claim_console(root: &Path, id: i64) -> Result<Value, String> {
    let row = resolve(root, id)?;
    let marker = file(root, id, "opening");
    let claim = || -> io::Result<bool> {
        let starting = fs::metadata(&marker).and_then(|file| file.modified()).ok()
            .and_then(|time| time.elapsed().ok()).is_some_and(|age| age < OPENING);
        if starting || take(&file(root, id, "lock"), false)?.is_none() {
            return Ok(true);
        }
        fs::write(&marker, "").map(|()| false)
    };
    let open = claim().map_err(|error| format!("cannot open the login of instance {id}: {error}"))?;
    Ok(json!({"open": open, "row": row}))
}

/// Give up a reserved terminal that did not open.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: nothing, or the file error.
pub fn release_console(root: &Path, id: i64) -> Result<(), String> {
    match fs::remove_file(file(root, id, "opening")) {
        Err(error) if error.kind() != io::ErrorKind::NotFound => Err(error.to_string()),
        _ => Ok(()),
    }
}

/// Move the login files of a renumbered account.
/// Parameters: root - tracker state directory; from - old number; to - new number.
/// Returns: None.
pub fn rename_files(root: &Path, from: i64, to: i64) {
    for kind in ["lock", "opening"] {
        if file(root, from, kind).exists() {
            if let Err(error) = fs::rename(file(root, from, kind), file(root, to, kind)) {
                eprintln!("codex accounts: cannot move a login file: {error}");
            }
        }
    }
}

/// Delete the login files of a removed account.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: None.
pub fn remove_files(root: &Path, id: i64) {
    for kind in ["lock", "opening"] {
        let _ = fs::remove_file(file(root, id, kind));
    }
}

/// Wait for Enter and sign in, until it works or the terminal closes.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: 0 after a login or beside another terminal, 1 when closed first, 2 for an unknown account.
pub fn console(root: &Path, id: i64) -> io::Result<i32> {
    let row = match resolve(root, id) {
        Ok(row) => row,
        Err(error) => {
            eprintln!("acc ca instance: {error}");
            return Ok(2);
        }
    };
    let (home, mut label) = (loose(row.get("home")), loose(row.get("label")));
    if label.is_empty() && id == PRIMARY {
        label = "primary".into();
    }
    let name = if label.is_empty() { format!("Codex account {id}") } else { format!("Codex account {id} ({label})") };
    let Some(_held) = take(&file(root, id, "lock"), false)? else {
        println!("A login console for {name} is already open.");
        return Ok(0);
    };
    let _ = release_console(root, id);
    println!("{name} needs ChatGPT sign-in.\nHome: {home}");
    loop {
        print!("Press Enter to open the ChatGPT sign-in page (close this window to skip): ");
        io::stdout().flush()?;
        if io::stdin().lock().read_line(&mut String::new())? == 0 {
            println!("\nSign-in skipped; nothing was changed.");
            return Ok(1);
        }
        let status = sign_in(root, id, &home)?;
        if status == 0 {
            println!("{name} is signed in. This window closes in 3 seconds.");
            std::thread::sleep(READING);
            return Ok(0);
        }
        println!("Sign-in did not finish (codex login exited {status}).");
    }
}

/// Run one `codex login` while no other account signs in.
/// Parameters: root - tracker state directory; id - account number; home - account home.
/// Returns: its exit status; 127 when Codex is missing. Every login uses the same local port.
fn sign_in(root: &Path, id: i64, home: &str) -> io::Result<i32> {
    let callback = root.join("codex-login/callback.lock");
    let _held = match take(&callback, false)? {
        Some(held) => Some(held),
        None => {
            println!("Another Codex account is signing in; waiting for it to finish...");
            take(&callback, true)?
        }
    };
    let wrapper = home_dir().join(".local/bin/codex");
    let program = if wrapper.is_file() { wrapper } else { PathBuf::from("codex") };
    let child = with_interrupt_kept(|| {
        Command::new(program).arg("login").env("CODEX_HOME", home).env(INSTANCE_ENV, id.to_string())
            .env("ACC_RAW_LAUNCH", "1").env("ACC_SKIP_TRACKER", "1").env("ATTS_SUPPRESS_ANNOUNCEMENTS", "1").status()
    });
    match child {
        Ok(status) => Ok(status.code().unwrap_or_else(|| 128 + status.signal().unwrap_or(0))),
        Err(error) => {
            println!("cannot start codex login: {error}");
            Ok(127)
        }
    }
}

/// Keep this process alive when Ctrl+C ends the program it runs.
/// Parameters: run - work during which Ctrl+C only reaches the child.
/// Returns: the result of the work.
fn with_interrupt_kept<T>(run: impl FnOnce() -> T) -> T {
    extern "C" fn nothing(_signal: libc::c_int) {}
    let handler = nothing as extern "C" fn(libc::c_int) as libc::sighandler_t;
    // SAFETY: the handler does nothing. A handler, unlike an ignored signal, is reset in the child.
    let before = unsafe { libc::signal(libc::SIGINT, handler) };
    let result = run();
    // SAFETY: this puts back the disposition that was read above.
    unsafe { libc::signal(libc::SIGINT, before) };
    result
}
