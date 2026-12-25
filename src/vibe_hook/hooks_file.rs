//! ACC's entries in Vibe's `hooks.toml`.

use super::invalid;
use crate::{atomic_file, pytext};
use std::fs;
use std::io;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use toml::{Table, Value};

/// One entry of `hooks.toml`.
struct Hook {
    name: &'static str,
    event: &'static str,
    matcher: Option<&'static str>,
    command: &'static str,
}

const EVENT_COMMAND: &str = r#""$HOME/.local/bin/acc-vibe-hook" >/dev/null 2>&1"#;
const HOOKS: [Hook; 6] = [
    Hook { name: "acc-session-id", event: "session_start", matcher: None, command: EVENT_COMMAND },
    Hook { name: "acc-turn-start", event: "pre_agent", matcher: Some("main"), command: EVENT_COMMAND },
    Hook { name: "acc-turn-complete", event: "post_agent", matcher: Some("main"), command: EVENT_COMMAND },
    Hook { name: "acc-turn-failed", event: "notification", matcher: Some("turn_failed"), command: EVENT_COMMAND },
    Hook {
        name: "acc-workflow-startup",
        event: "pre_agent",
        matcher: Some("main"),
        command: r#""$HOME/.local/bin/acc-vibe-hook" --workflow-context 2>/dev/null"#,
    },
    Hook {
        name: "acc-workflow-checkpoint",
        event: "post_tool",
        matcher: None,
        command: r#""$HOME/.local/bin/acc-vibe-hook" --workflow-checkpoint 2>/dev/null"#,
    },
];

/// Add the missing ACC hooks and keep everything else in the file.
/// Parameters: home - Vibe configuration directory.
/// Returns: nothing, or the reason the file was left alone.
pub fn install(home: &Path) -> io::Result<()> {
    eprintln!("hooks_file::install home={}", home.display());
    fs::create_dir_all(home)?;
    let path = home.join("hooks.toml");
    if path.is_symlink() {
        return Err(invalid(format!("refusing to replace symlink {}", path.display())));
    }
    let (original, mode) = match fs::read_to_string(&path) {
        Ok(text) => (text, fs::metadata(&path)?.permissions().mode() & 0o777),
        Err(error) if error.kind() == io::ErrorKind::NotFound => (String::new(), 0o600),
        Err(error) => return Err(error),
    };
    let missing = missing(&parse(&original)?)?;
    eprintln!("hooks_file::install missing={}", missing.len());
    if missing.is_empty() {
        return Ok(());
    }
    let mut updated = original.trim_end_matches(pytext::is_space).to_string() + "\n";
    for hook in missing {
        let matcher = hook.matcher.map_or(String::new(), |matcher| format!("match = \"{matcher}\"\n"));
        updated += &format!(
            "\n[[hooks]]\nname = \"{}\"\ntype = \"{}\"\n{matcher}command = '{}'\n",
            hook.name, hook.event, hook.command
        );
    }
    parse(&updated)?;
    atomic_file::write(&path, &updated, mode)
}

/// Read TOML text.
/// Parameters: text - document.
/// Returns: the table, or a syntax error.
fn parse(text: &str) -> io::Result<Table> {
    text.parse().map_err(|error: toml::de::Error| invalid(error.to_string()))
}

/// Find the ACC hooks that a configuration lacks.
/// Parameters: config - parsed `hooks.toml`.
/// Returns: the hooks to add, or an error when an entry is invalid or uses an ACC name differently.
fn missing(config: &Table) -> io::Result<Vec<&'static Hook>> {
    let entries = match config.get("hooks") {
        None => &[][..],
        Some(Value::Array(entries)) => entries,
        Some(_) => return Err(invalid("Vibe hooks must be an array")),
    };
    let mut missing: Vec<&Hook> = HOOKS.iter().collect();
    for entry in entries {
        let entry = entry.as_table().ok_or_else(|| invalid("invalid Vibe hook entry"))?;
        let field = |key: &str| entry.get(key).and_then(Value::as_str);
        let Some(hook) = HOOKS.iter().find(|hook| field("name") == Some(hook.name)) else { continue };
        let managed = field("type") == Some(hook.event)
            && field("command") == Some(hook.command)
            && (hook.matcher.is_none() || field("match") == hook.matcher);
        if !managed {
            return Err(invalid(format!("existing {} hook is not managed by ACC", hook.name)));
        }
        missing.retain(|other| other.name != hook.name);
    }
    Ok(missing)
}
