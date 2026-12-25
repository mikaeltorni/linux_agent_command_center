//! Program that Antigravity runs for its lifecycle hooks and status line.

use acc_tools::antigravity_hook::{self, dispatch, hooks_file};
use acc_tools::state;
use std::io::{self, Read};
use std::process::ExitCode;

/// Record one payload, or register the hooks.
/// Parameters: none; reads the command line, environment and standard input.
/// Returns: 1 when the hooks cannot be registered or the arguments are wrong, otherwise 0.
fn main() -> ExitCode {
    let arguments: Vec<String> = std::env::args_os().skip(1).map(|word| word.to_string_lossy().into_owned()).collect();
    let words: Vec<&str> = arguments.iter().map(String::as_str).collect();
    let (result, status) = match words[..] {
        ["--configure-hooks"] => (hooks_file::configure(&state::home_dir().join(".gemini/config/hooks.json")), ExitCode::FAILURE),
        ["--hook"] => (record(true), ExitCode::SUCCESS),
        [] => (record(false), ExitCode::SUCCESS),
        _ => (Err(io::Error::other("usage: acc-antigravity-hook [--hook | --configure-hooks]")), ExitCode::FAILURE),
    };
    if words == ["--hook"] {
        println!("{{}}");
    }
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-antigravity-hook: {error}");
            status
        }
    }
}

/// Record the payload on standard input. A problem must not disturb the agent.
/// Parameters: hook - whether a lifecycle hook started the program.
/// Returns: nothing, or the reason nothing was recorded.
fn record(hook: bool) -> io::Result<()> {
    let Some(launch) = antigravity_hook::launch(hook) else { return Ok(()) };
    let mut payload = Vec::new();
    io::stdin().read_to_end(&mut payload)?;
    let now = antigravity_hook::now();
    // Antigravity kills a slow status line, so its work continues in the background.
    if !hook && launch.hooks_enabled && !dispatch::detach()? {
        return Ok(());
    }
    antigravity_hook::handle(&launch, &payload, now)
}
