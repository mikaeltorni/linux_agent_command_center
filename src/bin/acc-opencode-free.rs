//! Background program for the daily free tier of OpenCode.

use acc_tools::opencode_free::{database_path, reading_path, resume, usage};
use acc_tools::state::{state_dir, store};
use acc_tools::tracker::Tracker;
use acc_tools::{clock, pyjson};
use serde_json::Value;
use std::io;
use std::os::unix::process::parent_id;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::{Duration, Instant};

const USAGE: &str = "usage: acc-opencode-free
       acc-opencode-free usage [--json] [--db PATH] [--state-home DIR] [--watch] [--interval SECONDS]
       acc-opencode-free continue [--dry-run] [--db PATH] [--state-dir DIR] [--watch] [--interval SECONDS]

Without arguments it runs beside the monitor: it publishes the usage every
15 seconds and continues blocked sessions every 5 seconds. Both commands also
take --now EPOCH, which replaces the current time.";
const PUBLISH_SECONDS: f64 = 15.0;
const CONTINUE_SECONDS: f64 = 5.0;

/// Command-line options of both commands.
#[derive(Default)]
struct Arguments {
    json: bool,
    dry_run: bool,
    watch: bool,
    database: Option<PathBuf>,
    root: Option<PathBuf>,
    interval: Option<f64>,
    now: Option<f64>,
}

impl Arguments {
    /// Read the options of one command.
    ///
    /// Parameters: words - options after the command; usage - whether it is the usage command.
    /// Returns: the options, or None when one is unknown, incomplete or not a number.
    fn parse(words: &[String], usage: bool) -> Option<Arguments> {
        let mut parsed = Arguments::default();
        let mut words = words.iter();
        while let Some(word) = words.next() {
            let (name, joined) = word.split_once('=').map_or((word.as_str(), None), |(name, value)| (name, Some(value)));
            let switch = match name {
                "--json" if usage => Some(&mut parsed.json),
                "--dry-run" if !usage => Some(&mut parsed.dry_run),
                "--watch" => Some(&mut parsed.watch),
                _ => None,
            };
            if let Some(switch) = switch {
                *switch = joined.is_none();
                if joined.is_some() {
                    return None;
                }
                continue;
            }
            let mut value = || joined.or_else(|| words.next().map(String::as_str));
            match name {
                "--db" => parsed.database = Some(value()?.into()),
                "--state-home" if usage => parsed.root = Some(value()?.into()),
                "--state-dir" if !usage => parsed.root = Some(value()?.into()),
                "--interval" => parsed.interval = Some(number(value()?)?),
                "--now" => parsed.now = Some(number(value()?)?),
                _ => return None,
            }
        }
        Some(parsed)
    }

    /// Tell the time to check for.
    ///
    /// Parameters: self - the options.
    /// Returns: epoch seconds.
    fn time(&self) -> f64 {
        self.now.unwrap_or_else(now)
    }
}

/// Read a finite number.
///
/// Parameters: text - option value.
/// Returns: the number, or None.
fn number(text: &str) -> Option<f64> {
    text.parse().ok().filter(|value: &f64| value.is_finite())
}

/// Read the clock.
///
/// Parameters: none.
/// Returns: epoch seconds.
fn now() -> f64 {
    clock::now_micros() as f64 / 1e6
}

/// Run beside the monitor, or run one command.
///
/// Parameters: none; reads the command line.
/// Returns: 0 on success, 1 for a failed command, 2 for wrong arguments.
fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    let (command, options) = match words.split_first() {
        None => return finish(serve()),
        Some((word, _)) if word == "--help" || word == "-h" => {
            println!("{USAGE}");
            return ExitCode::SUCCESS;
        }
        Some((word, rest)) if word == "usage" || word == "continue" => (word, Arguments::parse(rest, word == "usage")),
        Some((word, _)) => (word, None),
    };
    let Some(options) = options else {
        eprintln!("{USAGE}");
        return ExitCode::from(2);
    };
    let usage = command == "usage";
    let period = if usage { PUBLISH_SECONDS } else { CONTINUE_SECONDS };
    loop {
        let result = if usage { show_usage(&options) } else { show_continued(&options) };
        if !options.watch {
            return finish(result.map_err(io::Error::other));
        }
        if let Err(error) = result {
            eprintln!("acc-opencode-free: {error}");
        }
        std::thread::sleep(Duration::from_secs_f64(options.interval.unwrap_or(period).clamp(1.0, 86_400.0)));
    }
}

/// Turn a result into an exit status.
///
/// Parameters: result - outcome of the program.
/// Returns: success, or failure after printing the error.
fn finish(result: io::Result<()>) -> ExitCode {
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-opencode-free: {error}");
            ExitCode::FAILURE
        }
    }
}

/// Publish or print the usage once.
///
/// Parameters: options - command-line options.
/// Returns: nothing, or the error text.
fn show_usage(options: &Arguments) -> Result<(), String> {
    let database = options.database.clone().unwrap_or_else(|| database_path(""));
    let reading = usage::reading(&database, options.time(), usage::daily_cap())
        .map_err(|error| format!("cannot read {}: {error}", database.display()))?;
    if options.json {
        println!("{}", pyjson::dumps(&reading, Some(2), true));
        return Ok(());
    }
    let path = reading_path(options.root.as_deref());
    usage::publish(&path, &reading).map_err(|error| format!("cannot write {}: {error}", path.display()))?;
    println!("published {}", path.display());
    Ok(())
}

/// Continue blocked sessions once and print what was done.
///
/// Parameters: options - command-line options.
/// Returns: nothing; the check itself reports its errors.
fn show_continued(options: &Arguments) -> Result<(), String> {
    let state = options.root.clone().unwrap_or_else(state_dir);
    let check = resume::Options { database: options.database.clone(), state, dry_run: options.dry_run };
    let actions = resume::check(&check, options.time());
    println!("{}", pyjson::dumps(&Value::Array(actions), Some(1), true));
    Ok(())
}

/// Publish the usage from OpenCode's database, if there is one.
///
/// Parameters: database - database file.
/// Returns: the error text, empty on success or without OpenCode.
fn publish(database: &Path) -> String {
    if !database.exists() {
        return String::new();
    }
    let published = usage::reading(database, now(), usage::daily_cap())
        .map_err(io::Error::other)
        .and_then(|reading| usage::publish(&reading_path(None), &reading));
    published.err().map(|error| error.to_string()).unwrap_or_default()
}

/// Do both jobs until the monitor stops. Only one program runs at a time.
///
/// Parameters: none.
/// Returns: nothing once the parent is gone, or a lock error.
fn serve() -> io::Result<()> {
    let parent = parent_id();
    let tracker = Tracker::from_env();
    let _only = store::lock(&tracker.root.join("opencode-free.lock"))?;
    let options = resume::Options { database: None, state: tracker.root.clone(), dry_run: false };
    let (database, resuming) = (database_path(""), resume::enabled());
    let (mut published, mut shown) = (None::<Instant>, String::new());
    while parent_id() == parent {
        // Publishing replaces a passed reset with the next one, so check first.
        if resuming {
            resume::check(&options, now());
        }
        if published.is_none_or(|last| last.elapsed().as_secs_f64() >= PUBLISH_SECONDS) {
            let error = publish(&database);
            // A lasting error is logged once, not every time.
            if error != shown && !error.is_empty() {
                tracker.log.add(&format!("OpenCode free tier check failed error={error}"));
            }
            shown = error;
            published = Some(Instant::now());
        }
        let checked = Instant::now();
        while checked.elapsed().as_secs_f64() < CONTINUE_SECONDS && parent_id() == parent {
            std::thread::sleep(Duration::from_millis(500));
        }
    }
    Ok(())
}
