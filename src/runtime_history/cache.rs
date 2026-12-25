//! Keeps the periods of unchanged histories, and of deleted ones, in a database.

use super::sources::{self, Source};
use super::{source_spans, Span};
use rusqlite::{params, Connection, TransactionBehavior};
use std::collections::{BTreeMap, HashSet};
use std::fs::{self, OpenOptions};
use std::io;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use std::time::Duration;

const FILE_NAME: &str = "daily_agent_runtime_history.sqlite3";
/// Histories read at the same time.
const READERS: usize = 4;

/// One saved history.
struct Saved {
    signature: String,
    kind: String,
    /// Periods as JSON.
    spans: String,
}

/// Read all working periods, scanning only histories that changed.
///
/// Parameters: home - folder with the CLIs' own folders; state - ACC state folder; problems - messages to extend.
/// Returns: each period once with its CLI kind, ordered by history path, or why the cache is unusable.
pub fn collect(
    home: &Path, state: &Path, problems: &mut Vec<String>,
) -> Result<Vec<(String, String, f64, f64)>, Box<dyn std::error::Error>> {
    let sources = sources::find(home, state);
    let file = state.join(FILE_NAME);
    if sources.is_empty() && !file.is_file() {
        return Ok(Vec::new());
    }
    let mut database = open(state, &file)?;
    let mut saved = load(&database)?;
    let fresh = scan(&sources, &saved, problems);
    if !fresh.is_empty() {
        // Without the write, the next call scans these files again.
        if let Err(error) = store(&mut database, &fresh) {
            problems.push(format!("runtime history cache not saved: {error}"));
        }
        saved.extend(fresh);
    }
    let mut seen = HashSet::new();
    let mut result = Vec::new();
    for Saved { kind, spans, .. } in saved.into_values() {
        for (identity, start, end) in serde_json::from_str::<Vec<Span>>(&spans)? {
            if seen.insert((identity.clone(), start.to_bits(), end.to_bits())) {
                result.push((kind.clone(), identity, start, end));
            }
        }
    }
    Ok(result)
}

/// Open the cache, which only its owner may read.
///
/// Parameters: state - ACC state folder; file - cache file.
/// Returns: the database.
fn open(state: &Path, file: &Path) -> Result<Connection, Box<dyn std::error::Error>> {
    fs::create_dir_all(state)?;
    match OpenOptions::new().write(true).create_new(true).mode(0o600).open(file) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => return Err(error.into()),
        _ => {}
    }
    let database = Connection::open(file)?;
    database.busy_timeout(Duration::from_secs(2))?;
    database.execute(
        "CREATE TABLE IF NOT EXISTS source (path TEXT PRIMARY KEY, signature TEXT, kind TEXT, spans TEXT)", [],
    )?;
    Ok(database)
}

/// Read the saved histories.
///
/// Parameters: database - cache.
/// Returns: the histories by path.
fn load(database: &Connection) -> rusqlite::Result<BTreeMap<String, Saved>> {
    let mut statement = database.prepare("SELECT path, signature, kind, spans FROM source")?;
    let rows = statement.query_map([], |row| {
        Ok((row.get(0)?, Saved { signature: row.get(1)?, kind: row.get(2)?, spans: row.get(3)? }))
    })?;
    rows.collect()
}

/// Save changed histories together.
///
/// Parameters: database - cache; fresh - histories by path.
/// Returns: nothing, or the database error.
fn store(database: &mut Connection, fresh: &[(String, Saved)]) -> rusqlite::Result<()> {
    let change = database.transaction_with_behavior(TransactionBehavior::Immediate)?;
    for (path, row) in fresh {
        change.execute(
            "INSERT OR REPLACE INTO source VALUES (?, ?, ?, ?)", params![path, row.signature, row.kind, row.spans],
        )?;
    }
    change.commit()
}

/// Read every history that changed, several at a time.
///
/// Parameters: sources - all histories; saved - known histories; problems - messages to extend.
/// Returns: the changed histories by path; an unreadable one keeps its saved periods.
fn scan(sources: &[Source], saved: &BTreeMap<String, Saved>, problems: &mut Vec<String>) -> Vec<(String, Saved)> {
    let mut changed = Vec::new();
    for source in sources {
        let path = source.path.to_string_lossy().into_owned();
        match signature(source) {
            Ok(now) if saved.get(&path).is_some_and(|row| row.signature == now) => {}
            Ok(now) => changed.push((path, now, source)),
            Err(error) => problems.push(format!("runtime history source unreadable: {path} {error}")),
        }
    }
    let next = AtomicUsize::new(0);
    let read = || {
        let mut results = Vec::new();
        while let Some((path, now, source)) = changed.get(next.fetch_add(1, Ordering::Relaxed)) {
            let spans = source_spans(source.kind, &source.path, &source.sidecars)
                .and_then(|spans| Ok(serde_json::to_string(&spans)?));
            results.push((path, now, source.kind, spans));
        }
        results
    };
    let results = thread::scope(|scope| {
        let readers: Vec<_> = (1..READERS.min(changed.len())).map(|_| scope.spawn(read)).collect();
        let mut results = read();
        for reader in readers {
            results.extend(reader.join().expect("a reader does not panic"));
        }
        results
    });
    let mut fresh = Vec::new();
    for (path, now, kind, spans) in results {
        match spans {
            Ok(spans) => {
                fresh.push((path.clone(), Saved { signature: now.clone(), kind: kind.to_owned(), spans }));
            }
            Err(error) => problems.push(format!("runtime history source unreadable: {path} {error}")),
        }
    }
    fresh
}

/// Identify the content of a history. Earlier Python versions wrote the same text.
///
/// Parameters: source - history.
/// Returns: reader version, kind and the inode, change time and size of each file.
fn signature(source: &Source) -> io::Result<String> {
    let version = if matches!(source.kind, "grok" | "antigravity") { 1 } else { 2 };
    let mut files = Vec::new();
    for path in std::iter::once(&source.path).chain(&source.sidecars) {
        let stat = fs::metadata(path)?;
        let changed = i128::from(stat.mtime()) * 1_000_000_000 + i128::from(stat.mtime_nsec());
        files.push(format!("[{}, {changed}, {}]", stat.ino(), stat.size()));
    }
    Ok(format!("[{version}, \"{}\", [{}]]", source.kind, files.join(", ")))
}
