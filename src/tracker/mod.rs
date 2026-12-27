//! The tracker's live agent table, shared with the Python commands.

pub mod accounts;
pub mod commands;
pub mod console;
pub mod finish;
pub mod latest;
pub mod log;
pub mod lmstudio;
pub mod model_status;
pub mod names;
pub mod nested;
pub mod ownership;
pub mod queue;
pub mod quota;
pub mod scan;
mod sessions;
mod settings;
pub mod speech;
pub mod slots;
pub mod start;
pub mod status;
mod vibe;
pub mod windows;
pub mod watch;
pub mod worker;

use crate::nvidia_proxy::translate::truthy;
use crate::state::store;
use crate::{clock, pyjson};
use serde_json::{json, Map, Value};
use std::io;
use std::path::{Path, PathBuf};

pub type Object = Map<String, Value>;

/// Where one tracker keeps its files.
#[derive(Clone, Debug)]
pub struct Tracker {
    pub root: PathBuf,
    pub log: log::Log,
}

impl Tracker {
    /// Locate the tracker of the current user.
    /// Parameters: none; reads the environment.
    /// Returns: the tracker.
    pub fn from_env() -> Tracker {
        let root = crate::state::state_dir();
        eprintln!("Tracker::from_env root={}", root.display());
        Tracker { root, log: log::Log::from_env() }
    }

    /// Change the agent table under its lock, then announce when the last agent finished.
    /// An unreadable table is an error and stays as it is.
    /// Parameters: self - tracker files; change - edit that returns whether it altered the table.
    /// Returns: nothing, or the first file error.
    pub fn update(&self, change: impl FnOnce(&mut Object) -> bool) -> io::Result<()> {
        eprintln!("self={} change=<edit>", self.root.display());
        let result = self.edit_table(false, change);
        eprintln!("update={result:?}");
        result
    }

    /// Hold the state lock through recovery, modification and publication.
    /// Parameters: self - tracker files; reset - allow discarding invalid JSON only for an explicit reset;
    /// change - edit reporting whether to save the resulting table.
    /// Returns: completion status or a file error.
    fn edit_table(&self, reset: bool, change: impl FnOnce(&mut Object) -> bool) -> io::Result<()> {
        eprintln!("self={} reset={reset} change=<edit>", self.root.display());
        let path = self.root.join("state.json");
        let _lock = store::lock(&self.root.join("state.lock"))?;
        let mut state = match read_table(&path) {
            Err(error) if reset && matches!(error.kind(), io::ErrorKind::InvalidData | io::ErrorKind::UnexpectedEof) => Object::new(),
            result => result?,
        };
        let prepared = prepare(&mut state, &boot_id());
        if change(&mut state) | prepared {
            let mut document = Value::Object(state);
            document.sort_all_objects();
            store::replace(&path, &path.with_extension("tmp"), &(pyjson::dumps(&document, Some(2), true) + "\n"))?;
            let Value::Object(sorted) = document else { unreachable!("built from an object") };
            state = sorted;
        }
        let result = finish::announce(self, &state);
        eprintln!("edit_table={result:?}");
        result
    }
}

/// Read the live table without silently replacing unreadable data.
/// Parameters: path - agent table file, which may be absent on first use.
/// Returns: raw state or an error that identifies the file and recovery command.
fn read_table(path: &Path) -> io::Result<Object> {
    let result = store::read(path).map_err(|error| {
        io::Error::new(error.kind(), format!(
            "{} is damaged and was kept: {error}. To start with an empty agent table, run: codex-agent-tracker reset",
            path.display()
        ))
    });
    result
}

/// Supply the table to a caller already holding the tracker lock.
/// Parameters: path - live agent table.
/// Returns: the normalized table for this boot, or the file error.
pub(crate) fn load_state(path: &Path) -> io::Result<Object> {
    let mut state = read_table(path)?;
    prepare(&mut state, &boot_id());
    Ok(state)
}

/// Start a new table after a reboot and add the missing fields.
/// Parameters: state - agent table; boot - current boot identifier.
/// Returns: whether the table changed.
fn prepare(state: &mut Object, boot: &str) -> bool {
    let parallelism = std::env::var("ACC_QWEN_PARALLELISM").ok().and_then(|text| text.trim().parse::<i64>().ok()).unwrap_or(1);
    let mut changed = false;
    if text(state, "boot_id") != boot {
        *state = Object::from_iter([("boot_id".to_string(), json!(boot))]);
        changed = true;
    }
    let defaults = [
        ("agents", json!({})),
        ("retired_end_hook_agents", json!({})),
        ("lmstudio", json!({})),
        ("usage", json!({})),
        ("qwen_queue", json!([])),
        ("pending_qwen_interrupts", json!({})),
        ("settings", json!({"qwen_parallelism": parallelism})),
        ("shutdown_requested", json!(false)),
        ("shutdown_requested_at", Value::Null),
        ("session_watch_initialized", json!(false)),
        ("session_offsets", json!({})),
        ("session_context", json!({})),
    ];
    for (key, value) in defaults {
        if !state.contains_key(key) {
            state.insert(key.into(), value);
            changed = true;
        }
    }
    if let Some(settings) = state["settings"].as_object_mut() {
        if !settings.contains_key("qwen_parallelism") {
            settings.insert("qwen_parallelism".into(), json!(parallelism));
            changed = true;
        }
    }
    changed
}

/// Read the identifier of the current boot.
/// Parameters: none.
/// Returns: the identifier, or `unknown`.
pub fn boot_id() -> String {
    std::fs::read_to_string("/proc/sys/kernel/random/boot_id").map_or_else(|_| "unknown".into(), |text| text.trim().to_string())
}

/// Read a text field.
/// Parameters: row - agent or snapshot row; key - field name.
/// Returns: the text, empty for a missing field or another type.
pub fn text<'a>(row: &'a Object, key: &str) -> &'a str {
    row.get(key).and_then(Value::as_str).unwrap_or_default()
}

/// Read a field the way Python tests it.
/// Parameters: row - agent or snapshot row; key - field name.
/// Returns: whether the field holds a true value.
pub fn flag(row: &Object, key: &str) -> bool {
    row.get(key).is_some_and(truthy)
}

/// Read a process identifier.
/// Parameters: row - agent or queue row; key - field name.
/// Returns: the identifier, or 0.
pub fn pid(row: &Object, key: &str) -> i32 {
    row.get(key).and_then(Value::as_i64).and_then(|value| value.try_into().ok()).unwrap_or(0)
}

/// Read a table of rows.
/// Parameters: state - agent table; key - field name.
/// Returns: the rows by identifier, skipping entries that are not rows.
pub fn rows<'a>(state: &'a Object, key: &str) -> impl Iterator<Item = (&'a String, &'a Object)> {
    state.get(key).and_then(Value::as_object).into_iter().flatten().filter_map(|(id, row)| Some((id, row.as_object()?)))
}

/// Tell whether a process exists.
/// Parameters: pid - process identifier.
/// Returns: true for a live process, including one of another user.
pub fn alive(pid: i32) -> bool {
    // SAFETY: signal 0 only checks that the process exists.
    pid > 0 && (unsafe { libc::kill(pid, 0) } == 0 || io::Error::last_os_error().raw_os_error() == Some(libc::EPERM))
}

/// Write the current time as Python does.
/// Parameters: none.
/// Returns: the UTC time in ISO format.
pub fn now() -> String {
    clock::iso_micros(clock::now_micros())
}

/// Read a JSON object that may be missing or damaged.
/// Parameters: path - JSON file.
/// Returns: the object, empty when there is none.
pub fn read_or_empty(path: &Path) -> Object {
    store::read(path).unwrap_or_default()
}
