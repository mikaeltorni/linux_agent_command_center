//! Skill files that an agent session read successfully.
//!
//! Only a finished file read counts. The names are kept in one state file per
//! session, so they survive a deleted transcript.
mod command;
mod literal;
mod snapshot;
mod transcript;

use crate::pyjson;
use crate::state::store;
use serde::Deserialize;
use serde_json::{json, Map, Value};
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

/// One session and the place where its names are kept.
#[derive(Deserialize)]
pub struct Scope {
    /// Directory of the saved names.
    root: PathBuf,
    /// File stem of this session.
    key: String,
    /// Agent kind.
    pub provider: String,
    /// Data directory of the agent.
    pub home: String,
    /// Native session ID.
    pub runtime: String,
    /// File stem of the assigned workflow panel, if there is one.
    workflow: Option<String>,
}

impl Scope {
    /// Tell whether a transcript belongs to this session itself.
    ///
    /// Parameters: path - transcript found for the session.
    /// Returns: false for a session that only started this one.
    fn owns(&self, path: &Path) -> bool {
        match self.provider.as_str() {
            "claude" => true,
            "grok" => path.ends_with(Path::new(&self.runtime).join("updates.jsonl")),
            _ => path.file_stem().is_some_and(|stem| stem.to_string_lossy().ends_with(&format!("-{}", self.runtime))),
        }
    }
}

/// Add the reads that finished since the last call.
///
/// Parameters: scope - session; files - transcripts found for it.
/// Returns: every skill name read so far, or the first error of a state file.
pub fn collect(scope: &Scope, files: &[PathBuf]) -> io::Result<Value> {
    let _lock = store::lock(&scope.root.join(".lock"))?;
    let target = scope.root.join(format!("{}.json", scope.key));
    // Damaged state is rebuilt from the transcripts.
    let mut state = store::read(&target).unwrap_or_default();
    match scope.provider.as_str() {
        "cline" | "opencode" => {
            let saved = names(&mut state);
            for name in snapshot::skills(&scope.provider, Path::new(&scope.home), &scope.runtime) {
                add(saved, name);
            }
        }
        provider => {
            let mut own: Vec<_> = files.iter().filter(|path| scope.owns(path)).collect();
            if !matches!(provider, "claude" | "grok") {
                // Codex transcripts are listed newest first.
                own.reverse();
            }
            own.iter().for_each(|path| transcript::scan(path, provider, &mut state));
        }
    }
    let found = state.get("names").cloned().unwrap_or_else(|| json!([]));
    if !state.is_empty() {
        save(&target, state)?;
    }
    if let Some(workflow) = &scope.workflow {
        let mut panel = Map::new();
        panel.insert("session".into(), scope.key.clone().into());
        panel.insert("names".into(), found.clone());
        save(&scope.root.join(format!("{workflow}.json")), panel)?;
    }
    Ok(found)
}

/// Find the saved names.
///
/// Parameters: state - session state.
/// Returns: the list, created when missing or damaged.
fn names(state: &mut Map<String, Value>) -> &mut Vec<Value> {
    let entry = state.entry("names").or_insert_with(|| json!([]));
    if !entry.is_array() {
        *entry = json!([]);
    }
    entry.as_array_mut().expect("the entry is a list")
}

/// Add a name once.
///
/// Parameters: names - saved names; name - new name.
/// Returns: None.
fn add(names: &mut Vec<Value>, name: String) {
    if !names.iter().any(|known| *known == name) {
        names.push(name.into());
    }
}

/// Replace a state file when its content changed. The caller holds the lock.
///
/// Parameters: path - state file; data - new content.
/// Returns: nothing, or the first file error.
fn save(path: &Path, data: Map<String, Value>) -> io::Result<()> {
    if store::read(path).is_ok_and(|saved| saved == data) {
        return Ok(());
    }
    let temporary = path.with_extension("tmp");
    let text = pyjson::dumps(&Value::Object(data), None, true) + "\n";
    let mut file = OpenOptions::new().write(true).create(true).truncate(true).mode(0o600).open(&temporary)?;
    file.write_all(text.as_bytes())?;
    fs::rename(&temporary, path)
}

/// Read the skill name from a path to a skill file.
///
/// Parameters: path - path as the agent wrote it.
/// Returns: the name of the directory, or None for another file.
fn skill_of(path: &str) -> Option<String> {
    let mut parts = path.rsplit('/').filter(|part| !part.is_empty() && *part != ".");
    let file = parts.next()?;
    let folder = parts.next()?;
    (file.to_lowercase() == "skill.md").then(|| folder.to_owned())
}

/// Tell whether Python treats a value as true.
///
/// Parameters: value - JSON value, if present.
/// Returns: false for missing, null, false, zero and empty values.
fn truthy(value: Option<&Value>) -> bool {
    match value {
        None | Some(Value::Null) => false,
        Some(Value::Bool(flag)) => *flag,
        Some(Value::Number(number)) => number.as_f64() != Some(0.0),
        Some(Value::String(text)) => !text.is_empty(),
        Some(Value::Array(items)) => !items.is_empty(),
        Some(Value::Object(fields)) => !fields.is_empty(),
    }
}
