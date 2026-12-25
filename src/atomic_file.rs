//! Atomic replacement of small text files.

use std::fs::{self, OpenOptions, Permissions};
use std::io::{self, Write};
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::Path;

/// Replace a file through a temporary sibling, creating its parent directory.
/// Parameters: path - file to replace; text - complete new content; mode - permissions of the new file.
/// Returns: nothing, or the first filesystem error.
pub fn write(path: &Path, text: &str, mode: u32) -> io::Result<()> {
    eprintln!("atomic_file::write path={} bytes={} mode={mode:o}", path.display(), text.len());
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let mut name = path.file_name().unwrap_or_default().to_os_string();
    name.push(format!(".{}.tmp", std::process::id()));
    let temporary = path.with_file_name(name);
    let written = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .mode(mode)
        .open(&temporary)
        .and_then(|mut file| {
            // The umask narrows the mode given at creation.
            file.set_permissions(Permissions::from_mode(mode))?;
            file.write_all(text.as_bytes())
        })
        .and_then(|()| fs::rename(&temporary, path));
    if written.is_err() {
        let _ = fs::remove_file(&temporary);
    }
    eprintln!("atomic_file::write ok={}", written.is_ok());
    written
}
