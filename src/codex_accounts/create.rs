//! Create an account home from the ordinary one, without its login or history.

use super::registry::{account_home, change, number, primary_home, public, rows};
use super::PRIMARY;
use crate::clock;
use crate::state::home_dir;
use serde_json::{json, Value};
use std::fs;
use std::io;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::Path;
use std::process::{Command, Stdio};

/// Files that a new home starts with. The login is never copied.
const SEEDED: [&str; 3] = ["config.toml", "AGENTS.md", "hooks.json"];

/// Create the next free account.
/// Parameters: root - tracker state directory; label - optional name.
/// Returns: the public row, or why its home could not be made.
pub fn create(root: &Path, label: &str) -> Result<Value, String> {
    let row = change(root, |registry| {
        let id = (PRIMARY + 1..).find(|id| rows(registry).all(|row| number(row.get("id")) != Some(*id))).unwrap_or(PRIMARY + 1);
        let home = account_home(id);
        seed(&home, &primary_home()).map_err(|error| format!("cannot create Codex home {}: {error}", home.display()))?;
        let created = clock::iso_micros(clock::now_micros() / 1_000_000 * 1_000_000);
        let row = json!({"id": id, "home": home, "label": label.trim(), "builtin": false, "created_at": created});
        registry.get_mut("instances").and_then(Value::as_array_mut).ok_or("the account list has no rows")?.push(row.clone());
        Ok(row)
    })?;
    refresh_tts_hooks();
    Ok(Value::Object(public(row.as_object().ok_or("the account row is not an object")?)))
}

/// Copy settings and user skills into a new home.
/// Parameters: home - new account home; primary - ordinary Codex home.
/// Returns: nothing, or the first file error.
fn seed(home: &Path, primary: &Path) -> io::Result<()> {
    fs::create_dir_all(home)?;
    for name in SEEDED {
        if primary.join(name).is_file() {
            fs::copy(primary.join(name), home.join(name))?;
        }
    }
    seed_skills(&home.join("skills"), &primary.join("skills"))
}

/// Copy user skills and keep the ones the account already has.
/// Parameters: target - skills of the account; source - skills of the ordinary home.
/// Returns: nothing, or the first file error.
///
/// Codex makes the hidden `.system` skills itself. A link is made again with its real target.
fn seed_skills(target: &Path, source: &Path) -> io::Result<()> {
    if !source.is_dir() {
        return Ok(());
    }
    fs::create_dir_all(target)?;
    for skill in fs::read_dir(source)? {
        let skill = skill?;
        let (from, to) = (skill.path(), target.join(skill.file_name()));
        if skill.file_name().to_string_lossy().starts_with('.') || to.symlink_metadata().is_ok() {
            continue;
        }
        if !from.join("SKILL.md").is_file() {
            eprintln!("codex accounts: skipped invalid skill {}", from.display());
        } else if skill.file_type()?.is_symlink() {
            symlink(from.canonicalize()?, to)?;
        } else {
            copy_tree(&from, &to)?;
        }
    }
    Ok(())
}

/// Copy a directory and keep its links.
/// Parameters: from - source; to - new directory.
/// Returns: nothing, or the first file error.
fn copy_tree(from: &Path, to: &Path) -> io::Result<()> {
    fs::create_dir(to)?;
    for item in fs::read_dir(from)? {
        let item = item?;
        let (source, target, kind) = (item.path(), to.join(item.file_name()), item.file_type()?);
        if kind.is_symlink() {
            symlink(fs::read_link(source)?, target)?;
        } else if kind.is_dir() {
            copy_tree(&source, &target)?;
        } else {
            fs::copy(source, target)?;
        }
    }
    fs::set_permissions(to, fs::metadata(from)?.permissions())
}

/// Let the installed speech hooks learn about a new home.
/// Parameters: none.
/// Returns: None. A missing program is normal; a failure is reported.
fn refresh_tts_hooks() {
    let program = home_dir().join(".local/bin/tts-reconcile");
    if !fs::metadata(&program).is_ok_and(|file| file.is_file() && file.permissions().mode() & 0o111 != 0) {
        return;
    }
    let done = Command::new("timeout").arg("30").arg(&program).stdin(Stdio::null()).stdout(Stdio::null()).status();
    if !done.is_ok_and(|status| status.success()) {
        eprintln!("TTS hooks could not be refreshed; run tts-reconcile to retry.");
    }
}
