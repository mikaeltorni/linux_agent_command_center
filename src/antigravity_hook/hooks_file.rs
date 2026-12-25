//! ACC's entry in Antigravity's `hooks.json`.

use crate::state::store;
use crate::{installer_config, pyjson};
use serde_json::json;
use std::io;
use std::path::Path;

/// Register the lifecycle hooks and keep every other entry.
/// Parameters: path - `hooks.json`.
/// Returns: nothing, or the reason the file was left alone.
pub fn configure(path: &Path) -> io::Result<()> {
    eprintln!("hooks_file::configure path={}", path.display());
    let _lock = store::lock(&path.with_file_name("acc-hooks.lock"))?;
    let mut config = store::read(path)?;
    let entry = json!([{"command": "\"$HOME/.local/bin/acc-antigravity-hook\" --hook", "type": "command"}]);
    let desired = json!({"PreInvocation": entry, "Stop": entry});
    if config.get("acc-antigravity-lifecycle") == Some(&desired) {
        return Ok(());
    }
    config.insert("acc-antigravity-lifecycle".into(), desired);
    installer_config::write_text(path, &(pyjson::dumps(&config.into(), Some(2), true) + "\n"))
}
