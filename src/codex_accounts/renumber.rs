//! Move or remove an account together with everything that names it.

use super::registry::{account_home, change, find, home_of, loose, number, public, replace_preferred, rows, selected, Row};
use super::{login, INSTANCE_ENV, PRIMARY};
use crate::state::{registry as sessions, store};
use rusqlite::{Connection, OpenFlags};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

/// One account number and its home.
struct Account {
    id: i64,
    home: PathBuf,
}

/// Move an account to a free number and keep its conversations.
/// Parameters: root - tracker state directory; from - present number; to - free number.
/// Returns: the public row, or why nothing was moved.
///
/// Open panes keep their environment until they are resumed.
pub fn renumber(root: &Path, from: i64, to: i64) -> Result<Value, String> {
    let (row, old, new) = change(root, |registry| {
        let (old, new) = check_move(registry, from, to)?;
        if old.home != new.home && old.home.exists() {
            move_home(&old.home, &new.home)?;
        }
        if selected(registry) == from {
            registry.insert("selected".into(), json!(to));
        }
        let listed = registry.get_mut("instances").and_then(Value::as_array_mut).into_iter().flatten();
        let mut moved = Row::new();
        for row in listed.filter_map(Value::as_object_mut).filter(|row| number(row.get("id")) == Some(from)) {
            row.insert("id".into(), json!(to));
            row.insert("home".into(), json!(new.home));
            moved = row.clone();
        }
        Ok((moved, old, new))
    })?;
    replace_preferred(root, Some(from), to)?;
    rebind_sessions(root, &old, Some(&new))?;
    rebind_agents(root, &old, Some(&new));
    login::rename_files(root, from, to);
    Ok(Value::Object(public(&row)))
}

/// Remove an extra account and everything that points to it.
/// Parameters: root - tracker state directory; id - account number; keep_home - keep its directory.
/// Returns: the public row as it was, or why it was refused.
pub fn remove(root: &Path, id: i64, keep_home: bool) -> Result<Value, String> {
    if id == PRIMARY {
        return Err("cannot remove the primary Codex instance (id 1)".into());
    }
    let (row, old) = change(root, |registry| {
        let row = find(registry, id)?.clone();
        if selected(registry) == id {
            registry.insert("selected".into(), json!(PRIMARY));
        }
        if let Some(rows) = registry.get_mut("instances").and_then(Value::as_array_mut) {
            rows.retain(|row| number(row.get("id")) != Some(id));
        }
        let home = home_of(&row);
        Ok((public(&row), Account { id, home }))
    })?;
    replace_preferred(root, Some(id), 0)?;
    rebind_sessions(root, &old, None)?;
    rebind_agents(root, &old, None);
    login::remove_files(root, id);
    if !keep_home && old.home.exists() {
        fs::remove_dir_all(&old.home).map_err(|error| format!("cannot delete {}: {error}", old.home.display()))?;
    }
    Ok(Value::Object(row))
}

/// Check a move before anything changes.
/// Parameters: registry - account list; from - present number; to - wanted number.
/// Returns: the old and new account, or why the move is refused.
fn check_move(registry: &Row, from: i64, to: i64) -> Result<(Account, Account), String> {
    if from == PRIMARY {
        return Err("cannot move the primary Codex instance (id 1)".into());
    }
    if to == PRIMARY {
        return Err("cannot move onto the primary Codex instance (id 1)".into());
    }
    if to < PRIMARY {
        return Err(format!("target instance id must be >= {}, not {to}", PRIMARY + 1));
    }
    let home = home_of(find(registry, from)?);
    if rows(registry).any(|row| number(row.get("id")) == Some(to)) {
        return Err(format!("instance {to} already exists"));
    }
    // A home in a place of the user's own choice keeps that place.
    let target = if home == account_home(from) { account_home(to) } else { home.clone() };
    if target != home && target.symlink_metadata().is_ok() {
        return Err(format!("destination home already exists: {}", target.display()));
    }
    Ok((Account { id: from, home }, Account { id: to, home: target }))
}

/// Rename a home and update the conversation paths Codex saved in it.
/// Parameters: old - present home; new - free path.
/// Returns: nothing; after an error the home is back in its old place.
fn move_home(old: &Path, new: &Path) -> Result<(), String> {
    fs::rename(old, new).map_err(|error| format!("could not move Codex home to {}: {error}", new.display()))?;
    relocate_threads(old, new).map_err(|error| match fs::rename(new, old) {
        Ok(()) => format!("could not update the Codex thread index: {error}"),
        Err(undo) => format!("could not return {} to {}: {undo}", new.display(), old.display()),
    })
}

/// Point the conversation index of Codex at a moved home.
/// Parameters: old - former home; new - present home with the index.
/// Returns: nothing, or the database error.
fn relocate_threads(old: &Path, new: &Path) -> rusqlite::Result<()> {
    let path = new.join("state_5.sqlite");
    if !path.exists() {
        return Ok(());
    }
    let mut database = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_NO_MUTEX)?;
    database.busy_timeout(std::time::Duration::from_secs(5))?;
    let change = database.transaction()?;
    let threads: i64 = change.query_row("SELECT count(*) FROM sqlite_schema WHERE type = 'table' AND name = 'threads'", [], |row| row.get(0))?;
    if threads > 0 {
        let (old, new) = (old.to_string_lossy(), new.to_string_lossy());
        change.execute(
            "UPDATE threads SET rollout_path = ?1 || substr(rollout_path, length(?2) + 1)
             WHERE instr(rollout_path, ?3) = 1 OR instr(rollout_path, ?4) = 1",
            [new.as_ref(), old.as_ref(), &format!("{old}/sessions/"), &format!("{old}/archived_sessions/")],
        )?;
    }
    change.commit()
}

/// Move or clear the account of saved sessions.
/// Parameters: root - tracker state directory; old - former account; new - its new identity, or None.
/// Returns: nothing, or the registry error.
fn rebind_sessions(root: &Path, old: &Account, new: Option<&Account>) -> Result<(), String> {
    let (path, lock) = sessions::paths(root);
    let changed = store::update(&path, &lock, |document| {
        let mut changed = false;
        let rows = document.get_mut("sessions").and_then(Value::as_object_mut);
        for row in rows.into_iter().flat_map(|rows| rows.values_mut()).filter_map(Value::as_object_mut) {
            changed |= rebind_session(row, old, new);
        }
        changed
    });
    changed.map(|_| ()).map_err(|error| format!("cannot update the saved sessions: {error}"))
}

/// Move or clear the account of one saved session.
/// Parameters: row - session; old - former account; new - its new identity, or None.
/// Returns: whether the row changed.
fn rebind_session(row: &mut Row, old: &Account, new: Option<&Account>) -> bool {
    let mut changed = false;
    if let Some(env) = row.get_mut("launch_env").and_then(Value::as_object_mut) {
        let named = loose(env.get(INSTANCE_ENV)) == old.id.to_string();
        let housed = Path::new(&loose(env.get("CODEX_HOME"))) == old.home;
        if named || housed {
            changed = true;
            match new {
                Some(new) => {
                    env.insert(INSTANCE_ENV.into(), json!(new.id.to_string()));
                    env.insert("CODEX_HOME".into(), json!(new.home));
                }
                None => {
                    env.shift_remove(INSTANCE_ENV);
                    env.shift_remove("CODEX_HOME");
                }
            }
        }
    }
    for (field, prefix) in [("codex_failover_target", ""), ("cli_failover_target", "CX")] {
        if loose(row.get(field)) == format!("{prefix}{}", old.id) {
            changed = true;
            match new {
                Some(new) => row.insert(field.into(), json!(format!("{prefix}{}", new.id))),
                None => row.shift_remove(field),
            };
        }
    }
    changed
}

/// Move or clear the account of agents in the live table.
/// Parameters: root - tracker state directory; old - former account; new - its new identity, or None.
/// Returns: None. The table is rebuilt from live agents, so an error is only reported.
fn rebind_agents(root: &Path, old: &Account, new: Option<&Account>) {
    eprintln!("root={} old={} new={:?}", root.display(), old.id, new.map(|account| account.id));
    let path = root.join("state.json");
    if !path.is_file() {
        eprintln!("None");
        return;
    }
    let done = store::update(&path, &root.join("state.lock"), |document| {
        let mut changed = false;
        for group in ["agents", "retired_end_hook_agents", "retired_hook_agents"] {
            let rows = document.get_mut(group).and_then(Value::as_object_mut);
            for row in rows.into_iter().flat_map(|rows| rows.values_mut()).filter_map(Value::as_object_mut) {
                changed |= rebind_agent(row, old, new);
            }
        }
        changed
    });
    if let Err(error) = done {
        eprintln!("codex accounts: cannot update {}: {error}", path.display());
    }
    eprintln!("None");
}

/// Move or clear the account of one agent. Its window number is something else and stays.
/// Parameters: row - agent; old - former account; new - its new identity, or None.
/// Returns: whether the row changed.
fn rebind_agent(row: &mut Row, old: &Account, new: Option<&Account>) -> bool {
    let housed = Path::new(&loose(row.get("codex_home"))) == old.home;
    let named = loose(row.get("codex_instance")) == old.id.to_string();
    let numeric = row.get("codex_instance").is_some_and(Value::is_number);
    for (matched, field, value) in [
        (housed, "codex_home", new.map(|new| json!(new.home))),
        (named, "codex_instance", new.map(|new| if numeric { json!(new.id) } else { json!(new.id.to_string()) })),
    ] {
        match value {
            Some(value) if matched => drop(row.insert(field.into(), value)),
            None if matched => drop(row.shift_remove(field)),
            _ => {}
        }
    }
    housed || named
}
