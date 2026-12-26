//! The isolated ChatGPT logins that Codex sessions can use.
//!
//! Account 1 is the ordinary `~/.codex`. Every other account has its own home beside it. The
//! account list is `codex-instances.json` in the tracker state directory. A damaged list is
//! reported and kept: readers fall back to account 1, and changes are refused.

pub mod command;
pub mod create;
pub mod login;
pub mod registry;
pub mod renumber;

use crate::state;
use serde::Deserialize;
use serde_json::Value;
use std::path::PathBuf;

/// Variable that pins the account of one launch.
pub const INSTANCE_ENV: &str = "ACC_CODEX_INSTANCE";
/// Number of the account in `~/.codex`.
pub const PRIMARY: i64 = 1;

/// One request from the Python tracker.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    List,
    Registry,
    Selected,
    Preferred { root: Option<PathBuf> },
    Resolve { id: i64 },
    ResolveSelected,
    RequireSelectable { id: i64 },
    Select { id: i64 },
    Prefer { id: i64 },
    Create { label: String },
    Move { from: i64, to: i64 },
    Remove { id: i64, keep_home: bool },
    OpenLogin { id: i64 },
    LoginFailed { id: i64 },
    Command { arguments: Vec<String> },
}

/// Locate the directory that holds the account list.
/// Parameters: none; reads the environment.
/// Returns: the tracker state directory.
pub fn root() -> PathBuf {
    let named = |name| std::env::var(name).ok().map(|text| text.trim().to_owned()).filter(|text| !text.is_empty());
    named("ACC_TRACKER_STATE_DIR").or_else(|| named("ACC_STATE_DIR")).map_or_else(state::state_dir, PathBuf::from)
}

/// Run one operation.
/// Parameters: operation - decoded request.
/// Returns: the JSON result, or the reason for refusing it.
pub fn run(operation: Operation) -> Result<Value, String> {
    let root = root();
    let result = match operation {
        Operation::List => Value::Array(registry::list(&root)),
        Operation::Registry => Value::Object(registry::read(&root)),
        Operation::Selected => registry::selected(&registry::read(&root)).into(),
        Operation::Preferred { root: other } => registry::preferred(&other.unwrap_or(root)).into(),
        Operation::Resolve { id } => registry::resolve(&root, id)?,
        Operation::ResolveSelected => registry::resolve_selected(&root)?,
        Operation::RequireSelectable { id } => registry::require_selectable(&root, id).map(|()| Value::Null)?,
        Operation::Select { id } => registry::select(&root, id)?,
        Operation::Prefer { id } => registry::prefer(&root, id)?.into(),
        Operation::Create { label } => create::create(&root, &label)?,
        Operation::Move { from, to } => renumber::renumber(&root, from, to)?,
        Operation::Remove { id, keep_home } => renumber::remove(&root, id, keep_home)?,
        Operation::OpenLogin { id } => login::claim_console(&root, id)?,
        Operation::LoginFailed { id } => login::release_console(&root, id).map(|()| Value::Null)?,
        Operation::Command { arguments } => command::run(&root, &arguments),
    };
    Ok(result)
}
