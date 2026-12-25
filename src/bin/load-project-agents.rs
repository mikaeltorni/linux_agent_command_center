//! Claude Code SessionStart hook that prints the startup text.

use std::io::Write;

/// Print the startup text; the session continues whatever happens.
/// Parameters: none; reads the environment.
/// Returns: None.
fn main() {
    let cwd = std::env::current_dir().unwrap_or_default();
    let text = acc_tools::session_start::startup_text(|name| std::env::var(name).ok(), cwd);
    if let Err(error) = std::io::stdout().write_all(text.as_bytes()) {
        eprintln!("load-project-agents: {error}");
    }
}
