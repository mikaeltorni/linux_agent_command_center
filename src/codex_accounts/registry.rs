//! The account list, the selected account and the preferred account.

use super::{INSTANCE_ENV, PRIMARY};
use crate::clock;
use crate::pytext;
use crate::quota;
use crate::state::{home_dir, store};
use serde_json::{json, Map, Value};
use std::fs;
use std::path::{Path, PathBuf};

pub type Row = Map<String, Value>;

const FILE: &str = "codex-instances.json";
const LOCK: &str = "codex-instances.lock";
const PRIORITY: &str = "codex-priority";

/// Name the ordinary Codex home.
/// Parameters: none; reads the environment.
/// Returns: `~/.codex`.
pub fn primary_home() -> PathBuf {
    home_dir().join(".codex")
}

/// Name the home of an extra account.
/// Parameters: id - account number.
/// Returns: the directory beside `~/.codex`.
pub fn account_home(id: i64) -> PathBuf {
    home_dir().join(format!(".codex-account-{id}"))
}

/// Read a number that may be saved as text.
/// Parameters: value - stored value.
/// Returns: the number, or None.
pub fn number(value: Option<&Value>) -> Option<i64> {
    match value? {
        Value::String(text) => pytext::strip(text).parse().ok(),
        other => other.as_i64(),
    }
}

/// Write a stored text or number as text.
/// Parameters: value - stored value.
/// Returns: the text, empty for anything else.
pub fn loose(value: Option<&Value>) -> String {
    match value {
        Some(Value::String(text)) => text.clone(),
        Some(Value::Number(number)) => number.to_string(),
        _ => String::new(),
    }
}

/// Read the home of an account.
/// Parameters: row - account.
/// Returns: its saved home, or the usual place for its number.
pub fn home_of(row: &Row) -> PathBuf {
    let saved = loose(row.get("home"));
    if saved.is_empty() { account_home(number(row.get("id")).unwrap_or(PRIMARY)) } else { PathBuf::from(saved) }
}

/// Describe a list with only the ordinary account.
/// Parameters: none.
/// Returns: a new registry.
fn fresh() -> Row {
    let created = clock::iso_micros(clock::now_micros() / 1_000_000 * 1_000_000);
    let primary = json!({"id": PRIMARY, "home": primary_home(), "label": "", "builtin": true, "created_at": created});
    match json!({"version": 1, "selected": PRIMARY, "instances": [primary]}) {
        Value::Object(fields) => fields,
        _ => Row::new(),
    }
}

/// Check a saved list and complete it.
/// Parameters: saved - contents of the file, empty when it is missing.
/// Returns: the registry, or None when the file has contents without any account.
fn accept(mut saved: Row) -> Option<Row> {
    if saved.is_empty() {
        return Some(fresh());
    }
    let rows: Vec<Value> = saved.get("instances")?.as_array()?.iter()
        .filter(|row| row.as_object().is_some_and(|row| number(row.get("id")).is_some_and(|id| id != 0)))
        .cloned().collect();
    if rows.is_empty() {
        return None;
    }
    saved.insert("version".into(), json!(1));
    saved.insert("instances".into(), Value::Array(rows));
    let selected = selected(&saved);
    saved.insert("selected".into(), json!(selected));
    Some(saved)
}

/// Read the account list without changing it.
/// Parameters: root - tracker state directory.
/// Returns: the registry; only account 1 when the file is missing or damaged.
pub fn read(root: &Path) -> Row {
    let path = root.join(FILE);
    let saved = store::read(&path).map_err(|error| error.to_string());
    saved.and_then(|saved| accept(saved).ok_or_else(|| "it lists no account".into())).unwrap_or_else(|error| {
        eprintln!("codex accounts: {} is damaged and was kept: {error}", path.display());
        fresh()
    })
}

/// Change the account list while its lock is held.
/// Parameters: root - tracker state directory; edit - change; an error leaves the file alone.
/// Returns: the result of the change, or why it was refused.
pub fn change<T>(root: &Path, edit: impl FnOnce(&mut Row) -> Result<T, String>) -> Result<T, String> {
    let path = root.join(FILE);
    let mut result = Err("the account list was not read".to_owned());
    store::update(&path, &root.join(LOCK), |document| {
        let Some(mut registry) = accept(document.clone()) else {
            result = Err(format!("{} lists no account; repair or remove it first", path.display()));
            return false;
        };
        result = edit(&mut registry);
        if result.is_ok() {
            *document = registry;
        }
        result.is_ok()
    }).map_err(|error| format!("cannot change {}: {error}", path.display()))?;
    result
}

/// List the accounts of a registry.
/// Parameters: registry - account list.
/// Returns: its rows.
pub fn rows(registry: &Row) -> impl Iterator<Item = &Row> {
    registry.get("instances").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object)
}

/// Find one account.
/// Parameters: registry - account list; id - account number.
/// Returns: its row, or the error text that names the known accounts.
pub fn find(registry: &Row, id: i64) -> Result<&Row, String> {
    rows(registry).find(|row| number(row.get("id")) == Some(id)).ok_or_else(|| {
        let mut known: Vec<i64> = rows(registry).filter_map(|row| number(row.get("id"))).collect();
        known.sort_unstable();
        let known: Vec<String> = known.iter().map(i64::to_string).collect();
        format!("unknown Codex instance {id} (known: {})", known.join(", "))
    })
}

/// Read the account of later plain launches.
/// Parameters: registry - account list.
/// Returns: the selected number, or 1 when it is missing or not listed.
pub fn selected(registry: &Row) -> i64 {
    let id = number(registry.get("selected")).unwrap_or(PRIMARY);
    if rows(registry).any(|row| number(row.get("id")) == Some(id)) { id } else { PRIMARY }
}

/// Read the signed-in address from a login file without its secrets.
/// Parameters: home - account home.
/// Returns: the address or subject, or an empty text.
fn signed_in_as(home: &Path) -> String {
    let login = store::read(&home.join("auth.json")).unwrap_or_default();
    let nested = login.get("tokens").and_then(|tokens| tokens.get("id_token"));
    let token = nested.or_else(|| login.get("id_token")).and_then(Value::as_str).unwrap_or("");
    let claims = token.split('.').nth(1).and_then(decode).and_then(|bytes| serde_json::from_slice::<Row>(&bytes).ok()).unwrap_or_default();
    ["email", "preferred_username", "upn", "sub"].iter()
        .filter_map(|key| claims.get(*key).and_then(Value::as_str)).map(pytext::strip)
        .find(|text| !text.is_empty()).unwrap_or("").to_owned()
}

/// Decode URL-safe Base64.
/// Parameters: text - encoded text, with or without padding.
/// Returns: the bytes, or None for another character.
fn decode(text: &str) -> Option<Vec<u8>> {
    let (mut held, mut bits, mut bytes) = (0u32, 0, Vec::new());
    for character in text.trim_end_matches('=').bytes() {
        let value = match character {
            b'A'..=b'Z' => character - b'A',
            b'a'..=b'z' => character - b'a' + 26,
            b'0'..=b'9' => character - b'0' + 52,
            b'-' | b'+' => 62,
            b'_' | b'/' => 63,
            _ => return None,
        };
        held = (held << 6 | u32::from(value)) & 0xFFFF;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            bytes.push((held >> bits) as u8);
        }
    }
    Some(bytes)
}

/// Add the login state to an account.
/// Parameters: row - account.
/// Returns: a copy with `account` and `logged_in`.
pub fn public(row: &Row) -> Row {
    let home = home_of(row);
    let account = signed_in_as(&home);
    let mut result = row.clone();
    result.insert("logged_in".into(), json!(!account.is_empty() || home.join("auth.json").is_file()));
    result.insert("account".into(), json!(account));
    result
}

/// List every account with its login state.
/// Parameters: root - tracker state directory.
/// Returns: the rows in number order; the first use saves the list.
pub fn list(root: &Path) -> Vec<Value> {
    if !root.join(FILE).exists() {
        if let Err(error) = change(root, |_| Ok(())) {
            eprintln!("codex accounts: {error}");
        }
    }
    let registry = read(root);
    let current = selected(&registry);
    let mut listed: Vec<Row> = rows(&registry).map(public).collect();
    listed.sort_by_key(|row| number(row.get("id")));
    listed.into_iter().map(|mut row| {
        let chosen = number(row.get("id")) == Some(current);
        row.insert("selected".into(), json!(chosen));
        Value::Object(row)
    }).collect()
}

/// Read one account with its login state.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: the public row, or an error for an unknown number.
pub fn resolve(root: &Path, id: i64) -> Result<Value, String> {
    let registry = read(root);
    let mut row = public(find(&registry, id)?);
    row.insert("selected".into(), json!(selected(&registry) == id));
    Ok(Value::Object(row))
}

/// Find the accounts kept in reserve until their weekly quota resets.
/// Parameters: root - tracker state directory.
/// Returns: their numbers.
pub fn reserved(root: &Path) -> Vec<i64> {
    let now = clock::now_micros() as f64 / 1e6;
    quota::accounts::below_weekly_floor(root, &quota::status(), now).into_iter().collect()
}

/// Refuse an account that is kept in reserve.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: nothing, or why it cannot be used now.
pub fn require_selectable(root: &Path, id: i64) -> Result<(), String> {
    if reserved(root).contains(&id) {
        return Err(format!("CX{id} is unavailable until its weekly quota resets"));
    }
    Ok(())
}

/// Find the account of this launch.
/// Parameters: root - tracker state directory; reads `ACC_CODEX_INSTANCE` before the saved choice.
/// Returns: the public row, or why it cannot be used.
pub fn resolve_selected(root: &Path) -> Result<Value, String> {
    let pinned = std::env::var(INSTANCE_ENV).unwrap_or_default();
    let pinned = pytext::strip(&pinned);
    let id = if pinned.is_empty() {
        selected(&read(root))
    } else {
        pinned.parse().map_err(|_| format!("{INSTANCE_ENV}={pinned:?} is not a Codex instance id"))?
    };
    let row = resolve(root, id)?;
    require_selectable(root, id)?;
    Ok(row)
}

/// Save the account of later plain launches.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: the public row, or why it was refused.
pub fn select(root: &Path, id: i64) -> Result<Value, String> {
    resolve(root, id)?;
    require_selectable(root, id)?;
    change(root, |registry| {
        find(registry, id)?;
        registry.insert("selected".into(), json!(id));
        Ok(())
    })?;
    resolve(root, id)
}

/// Read the preferred account.
/// Parameters: root - tracker state directory.
/// Returns: its number, or 0 without a preference.
pub fn preferred(root: &Path) -> i64 {
    let saved = fs::read_to_string(root.join(PRIORITY)).unwrap_or_default();
    pytext::strip(&saved).parse().unwrap_or(0).max(0)
}

/// Save or clear the preferred account.
/// Parameters: root - tracker state directory; id - account number, or 0 to clear it.
/// Returns: the saved number, or why it was refused.
pub fn prefer(root: &Path, id: i64) -> Result<i64, String> {
    if id != 0 {
        resolve(root, id)?;
        require_selectable(root, id)?;
    }
    replace_preferred(root, None, id)?;
    Ok(id)
}

/// Write the preferred account while its lock is held.
/// Parameters: root - tracker state directory; from - only replace this number, or None for any;
///     to - new number, or 0 to clear it.
/// Returns: nothing, or the write error.
pub fn replace_preferred(root: &Path, from: Option<i64>, to: i64) -> Result<(), String> {
    let path = root.join(PRIORITY);
    let write = || {
        let _held = store::lock(&path.with_extension("lock"))?;
        if from.is_some_and(|from| preferred(root) != from) {
            return Ok(());
        }
        store::replace(&path, &path.with_extension("tmp"), &format!("{to}\n"))
    };
    write().map_err(|error: std::io::Error| format!("cannot save CX priority: {error}"))
}
