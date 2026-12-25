//! Reads the changed history files, saves the totals and builds the rates.

use super::logs::{Claude, Codex, Grok, UsageLog};
use super::retained::Retained;
use super::sources::{self, Format, Source};
use super::tail::Tail;
use super::vibe::{self, Console, Segment};
use super::{databases, documents, rates, Usage};
use serde_json::Value;
use std::collections::HashMap;
use std::fs::Metadata;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::Duration;

/// A log that was written within this time is probably still growing.
const ACTIVE: Duration = Duration::from_secs(3600);

/// Size and change time of a file and of its SQLite journal.
type Version = [i64; 4];

/// What is known about a history file.
#[derive(Default)]
struct Entry {
    version: Version,
    usage: Usage,
    log: Option<(Tail, Box<dyn UsageLog>)>,
}

/// Reads the history of one home directory again and again.
pub struct Scanner {
    home: PathBuf,
    state: PathBuf,
    files: HashMap<PathBuf, Entry>,
    segments: HashMap<PathBuf, Segment>,
}

impl Scanner {
    /// Prepare a scan.
    ///
    /// Parameters: home - home directory; state - tracker state directory.
    /// Returns: the scanner.
    pub fn new(home: PathBuf, state: PathBuf) -> Self {
        Self { home, state, files: HashMap::new(), segments: HashMap::new() }
    }

    /// Read what changed, publish the daily totals and build the rates.
    ///
    /// Parameters: now - epoch seconds, the end of the rate windows.
    /// Returns: the rate rows.
    pub fn scan(&mut self, now: f64) -> Value {
        let since = now - rates::HOUR;
        let before = Retained::read(&self.state);
        let mut retained = before.clone();
        let mut known = std::mem::take(&mut self.files);
        // Of the copies of a Codex session the fullest counts.
        let mut chosen: HashMap<(&str, String), PathBuf> = HashMap::new();
        for source in sources::find(&self.home) {
            let mut entry = known.remove(&source.path).unwrap_or_default();
            entry.refresh(&source, since);
            let file = source.path.to_string_lossy();
            retained.update(&file, &source.account, &entry.usage);
            if entry.usage.known {
                let kind = sources::kind(&source.account);
                let copy = chosen.entry((kind, sources::session_name(kind, &file).to_string())).or_insert_with(|| source.path.clone());
                if self.files.get(copy).is_some_and(|other| entry.usage.total > other.usage.total) {
                    copy.clone_from(&source.path);
                }
            }
            self.files.insert(source.path, entry);
        }
        let mut reports: HashMap<&str, Vec<(f64, i64)>> = HashMap::new();
        for ((kind, _), path) in &chosen {
            reports.entry(kind).or_default().extend(&self.files[path].usage.recent);
        }
        for usage in self.vibe(since).into_iter().filter(|usage| usage.known) {
            reports.entry("vibe").or_default().extend(usage.recent);
        }
        let console = Console::read(&self.state);
        retained.replace_old(&self.state, &console);
        retained.save(&self.state, &before);
        retained.publish(&self.home, &self.state, &console);
        eprintln!("files={} segments={}", self.files.len(), self.segments.len());
        rates::rows(&reports, now)
    }

    /// Read the new journal lines of Vibe.
    ///
    /// Parameters: since - start of the longest rate window.
    /// Returns: the usage of every session.
    fn vibe(&mut self, since: f64) -> Vec<Usage> {
        let mut known = std::mem::take(&mut self.segments);
        let mut usages = Vec::new();
        for paths in sources::vibe_sessions(&self.home) {
            for path in &paths {
                let mut segment = known.remove(path).unwrap_or_default();
                segment.refresh(path);
                self.segments.insert(path.clone(), segment);
            }
            usages.push(vibe::session(paths.iter().map(|path| &self.segments[path]), since));
        }
        usages
    }
}

/// Read size and change time.
///
/// Parameters: path - file.
/// Returns: the metadata and version, or None when the file is gone.
fn version(path: &Path) -> Option<(Metadata, Version)> {
    let stamp = |metadata: &Metadata| (metadata.mtime() * 1_000_000_000 + metadata.mtime_nsec(), metadata.len() as i64);
    let metadata = path.metadata().ok()?;
    let (changed, size) = stamp(&metadata);
    let mut journal = path.as_os_str().to_owned();
    journal.push("-wal");
    let (journal_changed, journal_size) = Path::new(&journal).metadata().map_or((0, 0), |journal| stamp(&journal));
    Some((metadata, [changed, size, journal_changed, journal_size]))
}

impl Entry {
    /// Read a file again when it changed.
    ///
    /// Parameters: source - history file; since - start of the longest rate window.
    /// Returns: nothing.
    fn refresh(&mut self, source: &Source, since: f64) {
        let path = &source.path;
        let Some((metadata, version)) = version(path) else {
            self.usage = Usage::default();
            return;
        };
        if version == self.version {
            return;
        }
        self.version = version;
        let fresh: fn(f64) -> Box<dyn UsageLog> = match source.format {
            Format::Codex => |since| Box::new(Codex::new(since)),
            Format::Claude => |since| Box::new(Claude::new(since)),
            Format::Grok => |since| Box::new(Grok::new(since)),
            Format::Gemini => return self.usage = documents::gemini(path, since),
            Format::Cline => return self.usage = documents::cline(path, since),
            Format::OpenCode => return self.usage = databases::opencode(path, since),
            Format::Antigravity => return self.usage = databases::antigravity(path, since),
        };
        let (mut tail, mut log) = self.log.take().unwrap_or_else(|| (Tail::default(), fresh(since)));
        if let Err(error) = tail.read(path, || fresh(since), &mut log) {
            eprintln!("cannot read {}: {error}", path.display());
        }
        self.usage = log.usage();
        let growing = metadata.modified().is_ok_and(|changed| changed.elapsed().is_ok_and(|age| age < ACTIVE));
        self.log = growing.then_some((tail, log));
    }
}
