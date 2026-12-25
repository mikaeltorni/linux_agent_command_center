//! Chooses the GNOME shortcut that opens the AFK agent status window.
//!
//! The default is the free letter closest to the left Super key.

use crate::process::output_within;
use crate::pyjson;
use crate::pytext::strip;
use crate::state::store;
use regex_lite::Regex;
use serde_json::Value;
use std::collections::BTreeSet;
use std::path::Path;
use std::process::Command;
use std::sync::LazyLock;
use std::time::Duration;

const MEDIA_KEYS_SCHEMA: &str = "org.gnome.settings-daemon.plugins.media-keys";
const SETTINGS_KEY: &str = "afk_status_hotkey";
/// This feature's own slot. Counting it as used would move the default on every reinstall.
const OWN_SLOT: &str = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-afk-status/";
const GSETTINGS_TIMEOUT: Duration = Duration::from_secs(10);
/// Letter rows with the x position of their first key and their y position, in key widths.
const ROWS: [(&str, f64, f64); 3] = [("qwertyuiop", 0.0, 1.0), ("asdfghjkl", 0.25, 2.0), ("zxcvbnm", 1.5, 3.0)];
const LEFT_SUPER: (f64, f64) = (2.125, 4.0);
/// GNOME hides all windows with this letter even when gsettings does not list it.
const RESERVED: &str = "d";

static QUOTED: LazyLock<Regex> = LazyLock::new(|| Regex::new("'([^']*)'").expect("valid pattern"));
static VALID: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^(?:<[A-Za-z0-9_]+>)*[^<>\s]+$").expect("valid pattern"));

/// Read quoted values from gsettings.
///
/// Parameters: arguments - gsettings arguments.
/// Returns: every non-empty value in single quotes, none when the command fails.
fn quoted(arguments: &[&str]) -> Vec<String> {
    let output = output_within(Command::new("gsettings").args(arguments), GSETTINGS_TIMEOUT).unwrap_or_default();
    let text = String::from_utf8_lossy(&output);
    QUOTED.captures_iter(&text).map(|found| found[1].to_string()).filter(|value| !value.is_empty()).collect()
}

/// Read the letter of a shortcut that holds Super.
///
/// Parameters: binding - shortcut such as `<Control><Super>s`; alone - whether Super must be the only modifier.
/// Returns: the lowercase letter, or None for any other shortcut.
fn super_letter(binding: &str, alone: bool) -> Option<String> {
    let (modifiers, key) = strip(binding).rsplit_once('>')?;
    let modifiers: BTreeSet<&str> = modifiers.strip_prefix('<')?.split("><").collect();
    let mut letters = key.chars();
    let letter = letters.next().filter(|letter| letter.is_alphabetic() && letters.next().is_none())?;
    let fits = modifiers.contains("Super") && (!alone || modifiers.len() == 1);
    fits.then(|| letter.to_lowercase().collect())
}

/// List the letters that shortcuts already use with Super.
///
/// Parameters: none; asks gsettings.
/// Returns: lowercase letters.
pub fn used_letters() -> BTreeSet<String> {
    let mut bindings = quoted(&["list-recursively"]);
    for slot in quoted(&["get", MEDIA_KEYS_SCHEMA, "custom-keybindings"]) {
        if slot.starts_with('/') && slot != OWN_SLOT {
            bindings.extend(quoted(&["get", &format!("{MEDIA_KEYS_SCHEMA}.custom-keybinding:{slot}"), "binding"]));
        }
    }
    let letters: BTreeSet<String> = bindings.iter().filter_map(|binding| super_letter(binding, false)).collect();
    eprintln!("afk_hotkey::used_letters bindings={} letters={}", bindings.len(), letters.len());
    letters
}

/// Choose the free letter closest to the left Super key.
///
/// Parameters: used - letters already taken.
/// Returns: the shortcut, or a message when no letter is free.
pub fn default_binding(used: &BTreeSet<String>) -> Result<String, String> {
    let mut best: Option<(f64, String)> = None;
    for (letters, left, y) in ROWS {
        for (x, letter) in (0..).map(f64::from).zip(letters.chars()) {
            let candidate = ((left + x - LEFT_SUPER.0).hypot(y - LEFT_SUPER.1), letter.to_string());
            let free = candidate.1 != RESERVED && !used.contains(&candidate.1);
            if free && best.as_ref().is_none_or(|best| candidate < *best) {
                best = Some(candidate);
            }
        }
    }
    let (_, letter) = best.ok_or("every letter key is already bound or reserved with Super")?;
    Ok(format!("<Super>{letter}"))
}

/// Bring a shortcut into GNOME's form.
///
/// Parameters: value - `<Super>f` or `super+f`.
/// Returns: the shortcut, or a message when it is malformed.
fn valid_binding(value: &str) -> Result<String, String> {
    let text = strip(value);
    let mut binding = String::new();
    if text.contains('<') {
        binding.push_str(text);
    } else {
        let mut key = "";
        for part in text.split('+').map(strip).filter(|part| !part.is_empty()) {
            let modifier = match part.to_lowercase().as_str() {
                "super" | "super_l" | "super_r" | "meta" => "<Super>",
                "ctrl" | "control" => "<Control>",
                "shift" => "<Shift>",
                "alt" | "altgr" | "mod1" => "<Alt>",
                _ => {
                    key = part;
                    continue;
                }
            };
            binding.push_str(modifier);
        }
        binding.push_str(key);
    }
    if VALID.is_match(&binding) { Ok(binding) } else { Err(format!("invalid hotkey binding: {value:?}")) }
}

/// Choose the shortcut to register: the requested one, else the saved one, else the default.
///
/// Parameters: requested - setting of the user, may be empty; settings - tracker settings file; used - lists taken letters.
/// Returns: the shortcut, or a message when the request is malformed or reserved.
pub fn resolve(requested: &str, settings: &Path, used: impl FnOnce() -> BTreeSet<String>) -> Result<String, String> {
    let reserved = |binding: &str| super_letter(binding, true).is_some_and(|letter| letter == RESERVED);
    let requested = strip(requested);
    if !requested.is_empty() && !["auto", "default", "scan"].contains(&requested.to_lowercase().as_str()) {
        let binding = valid_binding(requested)?;
        if reserved(&binding) {
            return Err(format!("binding {binding} uses a Super letter reserved for the system hide-all-windows hotkey"));
        }
        return Ok(binding);
    }
    let saved = store::read(settings).unwrap_or_default();
    let saved = saved.get(SETTINGS_KEY).and_then(Value::as_str).and_then(|value| valid_binding(value).ok());
    match saved.filter(|binding| !reserved(binding)) {
        Some(binding) => Ok(binding),
        None => default_binding(&used()),
    }
}

/// Save the shortcut in the tracker settings and keep every other setting.
///
/// Parameters: settings - tracker settings file; binding - shortcut.
/// Returns: the saved shortcut, or a message when it is malformed or the file cannot be changed.
pub fn persist(settings: &Path, binding: &str) -> Result<String, String> {
    let binding = valid_binding(binding)?;
    let failed = |error: std::io::Error| format!("{}: {error}", settings.display());
    let _lock = store::lock(&settings.with_file_name("state.lock")).map_err(failed)?;
    // Damaged settings are replaced, or the shortcut could never be saved again.
    let mut document = store::read(settings).unwrap_or_default();
    document.insert(SETTINGS_KEY.into(), binding.as_str().into());
    let mut document = serde_json::Value::Object(document);
    document.sort_all_objects();
    let text = pyjson::dumps(&document, Some(2), true) + "\n";
    store::replace(settings, &settings.with_extension("tmp"), &text).map_err(failed)?;
    Ok(binding)
}
