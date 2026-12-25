//! Dismiss Vibe's update notice, which would otherwise block an unattended start.

use super::invalid;
use crate::{atomic_file, pyjson};
use regex_lite::{NoExpand, Regex};
use serde_json::Value;
use std::fs;
use std::io;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use toml::Table;

/// Mark the cached release as dismissed. Vibe still starts when this fails.
/// Parameters: home - Vibe home of the launch.
/// Returns: None.
pub fn dismiss(home: &Path) {
    let result = dismiss_cached(home);
    eprintln!("update_notice::dismiss result={result:?}");
}

/// Update `cache.toml`, or the older `update_cache.json` when it holds no release.
/// Parameters: home - Vibe home.
/// Returns: nothing, or the reason nothing changed.
fn dismiss_cached(home: &Path) -> io::Result<()> {
    let path = home.join("cache.toml");
    let original = if path.is_file() { fs::read_to_string(&path)? } else { String::new() };
    let document: Table = original.parse().map_err(|error: toml::de::Error| invalid(error.to_string()))?;
    if let Some(cache) = document.get("update_cache").and_then(toml::Value::as_table).filter(|cache| !cache.is_empty()) {
        let field = |key: &str| cache.get(key).and_then(toml::Value::as_str);
        let dated = cache.get("stored_at_timestamp").is_some_and(toml::Value::is_integer);
        return match pending(field("latest_version"), field("dismissed_version"), dated) {
            Some(version) => match dismissed_toml(&original, &document, version) {
                Some(updated) => replace(&path, &original, &updated),
                None => Err(invalid("unrecognized update_cache layout")),
            },
            None => Ok(()),
        };
    }
    let path = home.join("update_cache.json");
    let original = fs::read_to_string(&path)?;
    let mut cache: Value = serde_json::from_str(&original)?;
    let dated = cache["stored_at_timestamp"].is_i64();
    let version = pending(cache["latest_version"].as_str(), cache["dismissed_version"].as_str(), dated).map(str::to_string);
    if let Some(version) = version {
        cache["dismissed_version"] = version.into();
        replace(&path, &original, &(pyjson::dumps(&cache, None, false) + "\n"))?;
    }
    Ok(())
}

/// Decide whether a cached release would show the notice.
/// Parameters: latest - cached version; dismissed - version already dismissed; dated - whether the cache has a timestamp.
/// Returns: the version to dismiss.
fn pending<'a>(latest: Option<&'a str>, dismissed: Option<&str>, dated: bool) -> Option<&'a str> {
    latest.filter(|_| dated && latest != dismissed)
}

/// Set the dismissed version in the text of `cache.toml`.
/// Parameters: original - file text; document - the same file parsed; version - version to dismiss.
/// Returns: the new text, or None when the edit would change anything else.
fn dismissed_toml(original: &str, document: &Table, version: &str) -> Option<String> {
    let pattern = |text: &str| Regex::new(text).expect("constant pattern");
    let start = pattern(r"(?m)^[ \t]*\[update_cache\][ \t]*(?:#[^\n]*)?\r?\n").find(original)?.end();
    let rest = &original[start..];
    let end = pattern(r"(?m)^[ \t]*\[").find(rest).map_or(rest.len(), |next| next.start());
    let line = format!("dismissed_version = {}", pyjson::dumps(&version.into(), None, true));
    let field = pattern(r"(?m)^[ \t]*dismissed_version[ \t]*=[^\r\n]*");
    let body = if field.is_match(&rest[..end]) {
        field.replace(&rest[..end], NoExpand(&line)).into_owned()
    } else {
        format!("{line}\n{}", &rest[..end])
    };
    let updated = format!("{}{body}{}", &original[..start], &rest[end..]);
    let mut expected = document.clone();
    expected.get_mut("update_cache")?.as_table_mut()?.insert("dismissed_version".into(), version.into());
    (updated.parse::<Table>().ok()? == expected).then_some(updated)
}

/// Replace a cache unless Vibe changed it meanwhile.
/// Parameters: path - cache file; original - text the edit started from; updated - new text.
/// Returns: nothing, or the file error.
fn replace(path: &Path, original: &str, updated: &str) -> io::Result<()> {
    if path.is_symlink() || fs::read_to_string(path)? != original {
        return Ok(());
    }
    atomic_file::write(path, updated, fs::metadata(path)?.permissions().mode() & 0o777)
}
