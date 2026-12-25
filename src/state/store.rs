//! Locking and replacement of shared JSON files.
use crate::pyjson;
use serde_json::{Map, Value};
use std::fs::{self, File};
use std::io;
use std::path::Path;

/// Take the exclusive lock that guards a state file.
/// Parameters: path - lock file, created with its directory when missing.
/// Returns: the open file; dropping it releases the lock. Fails on file errors.
pub fn lock(path: &Path) -> io::Result<File> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let file = File::options().append(true).create(true).open(path)?;
    file.lock()?;
    Ok(file)
}

/// Replace a state file while its lock is held.
/// Parameters: path - state file; temporary - fixed sibling the Python code also uses; text - contents.
/// Returns: nothing, or the first file error, which leaves the old file in place.
pub fn replace(path: &Path, temporary: &Path, text: &str) -> io::Result<()> {
    fs::write(temporary, text)?;
    fs::rename(temporary, path)
}

/// Read a JSON object.
/// Parameters: path - state file.
/// Returns: the object, empty when missing or another JSON type, or an error for unreadable JSON.
pub fn read(path: &Path) -> io::Result<Map<String, Value>> {
    match fs::read(path) {
        Ok(bytes) => match serde_json::from_slice(&bytes)? {
            Value::Object(object) => Ok(object),
            _ => Ok(Map::new()),
        },
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(Map::new()),
        Err(error) => Err(error),
    }
}

/// Change a JSON object under its lock, in the layout the Python code writes.
/// Parameters: path - state file; lock_path - its lock file; change - edit that returns whether to save.
/// Returns: whether the file was replaced. Unreadable JSON is an error and is never overwritten.
pub fn update(path: &Path, lock_path: &Path, change: impl FnOnce(&mut Map<String, Value>) -> bool) -> io::Result<bool> {
    let _lock = lock(lock_path)?;
    let mut document = read(path)?;
    let changed = change(&mut document);
    if changed {
        let mut value = Value::Object(document);
        value.sort_all_objects();
        replace(path, &path.with_extension("tmp"), &(pyjson::dumps(&value, Some(2), true) + "\n"))?;
    }
    eprintln!("store::update path={} changed={changed}", path.display());
    Ok(changed)
}
