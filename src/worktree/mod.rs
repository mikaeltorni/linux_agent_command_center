//! Tells which linked Git worktrees a session works in, from its own transcripts.
//!
//! CLIs often keep showing the launch directory after the work has moved. Only
//! the inputs of executed tool calls count, and only live linked worktrees.
//! They may belong to another repository than the one the session started in.

pub mod checkout;
mod changes;
pub(crate) mod extract;
mod files;
pub(crate) mod git;
pub(crate) mod records;

pub use changes::change_times;

use crate::pytext::strip;
use crate::state::{expand_home, home_dir};
use git::Lookups;
use memchr::memmem;
use serde::Deserialize;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::fs;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::Instant;

/// Identity of a file's content: inode, size and modification time.
type Signature = (u64, u64, i64, i64);

/// Kind of agent whose transcripts are read.
#[derive(Clone, Copy, PartialEq, Eq, Hash)]
enum Kind {
    Codex,
    Claude,
    Grok,
    Vibe,
    Antigravity,
}

/// One session as the caller names it.
#[derive(Deserialize)]
pub struct Session {
    #[serde(default)]
    kind: String,
    session: String,
    #[serde(default)]
    project: String,
    #[serde(default)]
    home: String,
}

impl Session {
    /// Name a session without its project.
    ///
    /// Parameters: kind - agent kind; session - native ID; home - data directory of the agent.
    /// Returns: the session.
    pub fn new(kind: &str, session: &str, home: &str) -> Self {
        Self { kind: kind.into(), session: session.into(), project: String::new(), home: home.into() }
    }
}

/// Worktrees named by a set of records.
#[derive(Clone, Default)]
struct Evidence {
    /// Per root: the number of records that name it, and the last one.
    roots: BTreeMap<String, (u64, u64)>,
}

impl Evidence {
    /// Read the position of the last record that names a worktree.
    ///
    /// Parameters: none.
    /// Returns: the position, 0 without evidence.
    fn end(&self) -> u64 {
        self.roots.values().map(|(_, last)| *last).max().unwrap_or(0)
    }

    /// Add evidence from later records.
    ///
    /// Parameters: later - evidence to add; offset - position before its first record.
    /// Returns: None.
    fn add(&mut self, later: Evidence, offset: u64) {
        for (root, (hits, last)) in later.roots {
            let entry = self.roots.entry(root).or_default();
            *entry = (entry.0 + hits, offset + last);
        }
    }
}

/// What is known of one session between requests.
#[derive(Default)]
struct Known {
    scanned: Option<HashSet<PathBuf>>,
    tails: HashMap<PathBuf, (Signature, Evidence)>,
    rollout_tails: HashMap<PathBuf, (Signature, Vec<String>)>,
    selected: String,
    roots: BTreeSet<String>,
}

/// Finds worktrees and keeps what later requests can reuse.
#[derive(Default)]
pub struct Resolver {
    finder: files::Finder,
    sessions: HashMap<(Kind, String, String, PathBuf), Known>,
    edits: HashMap<PathBuf, (Signature, Vec<String>)>,
    /// Messages for the caller's log, with their level.
    pub events: Vec<(&'static str, String)>,
}

/// Name the kind of transcripts an agent writes.
///
/// Parameters: name - agent kind; unknown kinds write Codex rollouts.
/// Returns: the transcript kind.
fn kind_of(name: &str) -> Kind {
    match strip(name).to_lowercase().as_str() {
        "claude" => Kind::Claude,
        "grok" => Kind::Grok,
        "vibe" => Kind::Vibe,
        "antigravity" => Kind::Antigravity,
        _ => Kind::Codex,
    }
}

/// Read a directory setting from the environment.
///
/// Parameters: name - variable.
/// Returns: its text, empty when unset.
fn setting(name: &str) -> String {
    std::env::var(name).unwrap_or_default()
}

/// Pick the first directory that is set.
///
/// Parameters: choices - candidates in order; default - path below the user's home.
/// Returns: the expanded directory.
fn first_home(choices: [&str; 2], default: &str) -> PathBuf {
    let home = home_dir();
    match choices.iter().find(|choice| !choice.is_empty()) {
        Some(choice) => expand_home(choice, &home),
        None => home.join(default),
    }
}

/// Locate a CLI's own store.
///
/// Parameters: kind - transcript kind; given - directory from the caller; prefer_given - let it win over the environment.
/// Returns: the expanded directory; for Codex exactly the given one.
fn provider_home(kind: Kind, given: &str, prefer_given: bool) -> PathBuf {
    let (variable, default) = match kind {
        Kind::Codex => return expand_home(given, &home_dir()),
        Kind::Claude => ("CLAUDE_CONFIG_DIR", ".claude"),
        Kind::Grok => ("GROK_HOME", ".grok"),
        Kind::Vibe => ("VIBE_HOME", ".vibe"),
        Kind::Antigravity => ("ANTIGRAVITY_HOME", ".gemini/antigravity-cli"),
    };
    let value = setting(variable);
    if prefer_given { first_home([given, &value], default) } else { first_home([&value, given], default) }
}

/// Identify the current content of a file.
///
/// Parameters: path - file.
/// Returns: its signature.
fn signature(path: &Path) -> io::Result<Signature> {
    let stat = fs::metadata(path)?;
    Ok((stat.ino(), stat.size(), stat.mtime(), stat.mtime_nsec()))
}

/// The one field needed from a Claude record without tool calls.
#[derive(Deserialize)]
struct Folder {
    #[serde(default)]
    cwd: Value,
}

/// Collect the paths one transcript line names.
///
/// Lines that cannot hold a tool call are skipped before parsing.
///
/// Parameters: kind - transcript kind; line - one line; out - receives the paths in reading order.
/// Returns: None.
fn line_paths(kind: Kind, line: &[u8], out: &mut Vec<String>) {
    let (needle, read): (&[u8], fn(&Value, &mut Vec<String>)) = match kind {
        Kind::Codex => (b"\"custom_tool_call\"", extract::codex),
        Kind::Claude => (b"\"tool_use\"", extract::claude),
        Kind::Grok => (b"tool_call", extract::grok),
        Kind::Vibe => (b"", extract::vibe),
        Kind::Antigravity => (b"PLANNER_RESPONSE", extract::antigravity),
    };
    if memmem::find(line, needle).is_some() {
        if let Some(record) = extract::parse(line) {
            read(&record, out);
        }
    } else if kind == Kind::Claude {
        if let Ok(record) = serde_json::from_slice::<Folder>(line) {
            extract::absolute_paths(&record.cwd, out);
        }
    }
}

impl Resolver {
    /// Find the worktree a session works in now.
    ///
    /// Parameters: session - session to look up.
    /// Returns: the worktree root, or the resolved project path when there is none.
    pub fn latest(&mut self, session: &Session) -> String {
        self.resolve(session, &mut Lookups::default()).0
    }

    /// Find every live worktree a session used, including its launch directory.
    ///
    /// Parameters: session - session to look up.
    /// Returns: the sorted worktree roots.
    pub fn all(&mut self, session: &Session) -> Vec<String> {
        let mut lookups = Lookups::default();
        let (_, project, mut roots) = self.resolve(session, &mut lookups);
        roots.retain(|root| !lookups.root(root).is_empty());
        roots.insert(lookups.root(&project));
        roots.remove("");
        roots.into_iter().collect()
    }

    /// Find the transcript files of a session.
    ///
    /// Parameters: session - session to look up; its home wins over the environment.
    /// Returns: the files, newest first for Codex and oldest first otherwise.
    pub fn files(&mut self, session: &Session) -> Vec<PathBuf> {
        let kind = kind_of(&session.kind);
        if session.session.is_empty() || (kind == Kind::Codex && session.home.is_empty()) {
            return Vec::new();
        }
        self.find(kind, &session.session, &provider_home(kind, &session.home, true))
    }

    /// Find the worktrees an Antigravity session edited files in.
    ///
    /// Parameters: session - session to look up; its home wins over the environment.
    /// Returns: the sorted worktree roots.
    pub fn antigravity_edits(&mut self, session: &Session) -> Vec<String> {
        let mut lookups = Lookups::default();
        let mut roots = BTreeSet::new();
        for path in files::antigravity(&session.session, &provider_home(Kind::Antigravity, &session.home, true)) {
            let Ok(now) = signature(&path) else { continue };
            if self.edits.get(&path).is_none_or(|(known, _)| *known != now) {
                let mut found = Vec::new();
                let read = records::each_line(&path, false, |line| {
                    if memmem::find(line, b"PLANNER_RESPONSE").is_some() {
                        extract::parse(line).iter().for_each(|record| extract::antigravity_edits(record, &mut found));
                    }
                });
                self.report(&path, read);
                found.sort();
                found.dedup();
                self.edits.insert(path.clone(), (now, found));
            }
            roots.extend(self.edits[&path].1.iter().map(|edited| lookups.root(edited)));
        }
        roots.remove("");
        roots.into_iter().collect()
    }

    /// Read the records of Vibe transcripts.
    ///
    /// Parameters: files - transcripts in order; tail_only - read only the end of each.
    /// Returns: the JSON objects they hold.
    pub fn vibe_records(&mut self, files: &[PathBuf], tail_only: bool) -> Vec<Value> {
        let mut all = Vec::new();
        for path in files {
            match records::vibe(path, tail_only) {
                Ok(records) => all.extend(records),
                Err(error) => self.report(path, Err(error)),
            }
        }
        all
    }

    /// Find a session's transcripts in a known store.
    ///
    /// Parameters: kind - transcript kind; session - session ID; home - store.
    /// Returns: the files.
    fn find(&mut self, kind: Kind, session: &str, home: &Path) -> Vec<PathBuf> {
        match kind {
            Kind::Codex => self.finder.codex(session, home, Instant::now()),
            Kind::Claude => files::claude(session, home),
            Kind::Grok => files::grok(session, home),
            Kind::Vibe => self.finder.vibe(session, home),
            Kind::Antigravity => files::antigravity(session, home),
        }
    }

    /// Note an unreadable transcript for the log.
    ///
    /// Parameters: path - transcript; result - outcome of reading it.
    /// Returns: None.
    fn report(&mut self, path: &Path, result: io::Result<()>) {
        if let Err(error) = result {
            self.events.push(("warning", format!("transcript read failed path={}: {error}", path.display())));
        }
    }

    /// Update what is known of a session.
    ///
    /// Parameters: session - session to look up; lookups - answers shared in this request.
    /// Returns: its current directory, resolved project path and every worktree seen so far.
    fn resolve(&mut self, session: &Session, lookups: &mut Lookups) -> (String, String, BTreeSet<String>) {
        let kind = kind_of(&session.kind);
        let expanded = expand_home(&session.project, &home_dir());
        let project = git::resolve(&expanded).unwrap_or(expanded).to_string_lossy().into_owned();
        let home = provider_home(kind, &session.home, false);
        let named = !session.session.is_empty() && !(kind == Kind::Codex && session.home.is_empty());
        let files = if named { self.find(kind, &session.session, &home) } else { Vec::new() };
        let key = (kind, strip(&session.session).to_string(), project.clone(), home);
        let mut known = self.sessions.remove(&key).unwrap_or_default();
        let (latest, seen) = if kind == Kind::Codex {
            self.codex_roots(&mut known, &files, &project, lookups)
        } else {
            self.provider_roots(kind, &mut known, &files, lookups)
        };
        let before = known.roots.len();
        known.roots.extend(seen);
        if known.roots.len() != before {
            self.events.push(("info", format!("session worktree set changed id={} count={}", key.1, known.roots.len())));
        }
        if !latest.is_empty() {
            if known.selected != latest {
                self.events.push(("info", format!("session worktree selected id={} root={latest}", key.1)));
            }
            known.selected = latest;
        } else if !known.selected.is_empty() && lookups.root(&known.selected).is_empty() {
            known.selected.clear();
        }
        let current = if known.selected.is_empty() { project.clone() } else { known.selected.clone() };
        let roots = known.roots.clone();
        self.sessions.insert(key, known);
        (current, project, roots)
    }

    /// Find the worktrees named by Codex rollouts.
    ///
    /// The first request reads the files whole, later ones only their ends. A
    /// session without files keeps its full scan for when they appear.
    ///
    /// Parameters: known - state of the session; files - rollouts, newest first; project - base of relative paths; lookups - shared answers.
    /// Returns: the last worktree named, or "", and all of them.
    fn codex_roots(&mut self, known: &mut Known, files: &[PathBuf], project: &str, lookups: &mut Lookups) -> (String, Vec<String>) {
        let tail_only = known.scanned.is_some();
        if !files.is_empty() {
            known.scanned.get_or_insert_default();
        }
        let (mut latest, mut seen) = (String::new(), BTreeSet::new());
        for path in files.iter().rev() {
            // Take the signature first, so a write during the read forces another.
            let now = match signature(path) {
                Ok(now) => now,
                Err(error) => {
                    self.report(path, Err(error));
                    continue;
                }
            };
            let kept = known.rollout_tails.get(path).filter(|(old, _)| tail_only && *old == now);
            let paths = if let Some((_, paths)) = kept {
                paths.clone()
            } else {
                let mut paths = Vec::new();
                let read = records::each_line(path, tail_only, |line| line_paths(Kind::Codex, line, &mut paths));
                self.report(path, read);
                let paths = by_last_use(paths);
                if tail_only {
                    known.rollout_tails.insert(path.clone(), (now, paths.clone()));
                }
                paths
            };
            for named in paths {
                let whole = if named.starts_with(['/', '~']) { named } else { format!("{project}/{named}") };
                let root = lookups.root(&whole);
                if !root.is_empty() {
                    seen.insert(root.clone());
                    latest = root;
                }
            }
        }
        (latest, seen.into_iter().collect())
    }

    /// Find the worktrees named by the transcripts of the other CLIs.
    ///
    /// Grok repeats noisy updates, so there the most used worktree wins and one
    /// mention does not count. For the others the newest one is a deliberate move.
    ///
    /// Parameters: kind - transcript kind; known - state of the session; files - transcripts, oldest first; lookups - shared answers.
    /// Returns: the selected worktree, or "", and every one with enough mentions.
    fn provider_roots(&mut self, kind: Kind, known: &mut Known, files: &[PathBuf], lookups: &mut Lookups) -> (String, Vec<String>) {
        let mut evidence = Evidence::default();
        if !files.is_empty() {
            let scanned = known.scanned.get_or_insert_default();
            let (seen, fresh): (Vec<_>, Vec<_>) = files.iter().partition(|path| scanned.contains(*path));
            let mut tails = HashMap::new();
            let mut offset = 0;
            for path in seen {
                let Ok(now) = signature(path) else { continue };
                let entry = match known.tails.remove(path) {
                    Some(entry) if entry.0 == now => entry,
                    _ => (now, self.scan(kind, &[path], true, lookups)),
                };
                let mut live = entry.1.clone();
                live.roots.retain(|root, _| lookups.is_root(root));
                evidence.add(live, offset);
                offset += entry.1.end();
                tails.insert(path.clone(), entry);
            }
            known.tails = tails;
            if !fresh.is_empty() {
                let offset = evidence.end();
                evidence.add(self.scan(kind, &fresh, false, lookups), offset);
                scanned.extend(fresh.into_iter().cloned());
            }
        }
        let grok = kind == Kind::Grok;
        evidence.roots.retain(|_, (hits, _)| *hits >= if grok { 2 } else { 1 });
        let best = evidence.roots.iter().max_by_key(|(_, (hits, last))| (if grok { *hits } else { 0 }, *last));
        (best.map(|(root, _)| root.clone()).unwrap_or_default(), evidence.roots.into_keys().collect())
    }

    /// Count the worktrees named by transcript records.
    ///
    /// Parameters: kind - transcript kind; files - transcripts, oldest first; tail_only - read only their ends; lookups - shared answers.
    /// Returns: the evidence.
    fn scan(&mut self, kind: Kind, files: &[&PathBuf], tail_only: bool, lookups: &mut Lookups) -> Evidence {
        let (mut evidence, mut position, mut paths) = (Evidence::default(), 0, Vec::new());
        let mut count = |paths: &mut Vec<String>| {
            // Of several worktrees in one record, the last one named is the newest.
            let roots = by_last_use(paths.drain(..).map(|path| lookups.root(&path)).collect());
            for root in roots.into_iter().filter(|root| !root.is_empty()) {
                position += 1;
                let entry = evidence.roots.entry(root).or_default();
                *entry = (entry.0 + 1, position);
            }
        };
        for path in files {
            let read = if kind == Kind::Vibe {
                records::vibe(path, tail_only).map(|records| {
                    for record in records {
                        extract::vibe(&record, &mut paths);
                        count(&mut paths);
                    }
                })
            } else {
                records::each_line(path, tail_only, |line| {
                    line_paths(kind, line, &mut paths);
                    count(&mut paths);
                })
            };
            self.report(path, read);
        }
        evidence
    }
}

/// Drop repeated paths, keeping the last use of each.
///
/// Parameters: paths - paths in reading order.
/// Returns: distinct paths ordered by their last use.
fn by_last_use(mut paths: Vec<String>) -> Vec<String> {
    let mut seen = HashSet::new();
    paths.reverse();
    paths.retain(|path| seen.insert(path.clone()));
    paths.reverse();
    paths
}

/// Find the linked worktree that contains a path.
///
/// Parameters: path - file or directory.
/// Returns: the worktree root, or "".
pub fn root(path: &str) -> String {
    Lookups::default().root(path)
}
