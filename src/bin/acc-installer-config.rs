//! Installer command that edits the config files of agent CLIs.

use acc_tools::installer_config as config;
use std::path::PathBuf;
use std::process::ExitCode;

const USAGE: &str = "usage: acc-installer-config COMMAND FILE
  configure-claude-notifications SETTINGS_FILE HOOK
  remove-claude-notifications SETTINGS_FILE HOOK
  configure-claude-attribution SETTINGS_FILE
  configure-codex-attribution CONFIG_FILE
  configure-vibe-attribution CONFIG_FILE
  configure-cursor-attribution CONFIG_FILE";

/// Run one config edit.
/// Parameters: none; the arguments are a command and its files.
/// Returns: 0 on success, 1 for a file error, 2 for wrong arguments.
fn main() -> ExitCode {
    let args: Vec<PathBuf> = std::env::args_os().skip(1).map(PathBuf::from).collect();
    let command = args.first().and_then(|name| name.to_str()).unwrap_or_default();
    let result = match (command, args.get(1..).unwrap_or_default()) {
        ("configure-claude-notifications", [settings, hook]) => config::claude_notifications(settings, hook),
        ("remove-claude-notifications", [settings, hook]) => config::remove_claude_notifications(settings, hook),
        ("configure-claude-attribution", [settings]) => config::claude_attribution(settings),
        ("configure-codex-attribution", [file]) => config::codex_attribution(file),
        ("configure-vibe-attribution", [file]) => config::vibe_attribution(file),
        ("configure-cursor-attribution", [file]) => config::cursor_attribution(file),
        _ => {
            eprintln!("{USAGE}");
            return ExitCode::from(2);
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-installer-config {command}: {error}");
            ExitCode::FAILURE
        }
    }
}
