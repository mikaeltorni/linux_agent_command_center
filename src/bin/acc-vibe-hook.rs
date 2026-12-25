//! Hook program that Mistral Vibe runs for ACC sessions.

use acc_tools::vibe_hook;
use std::process::ExitCode;

/// Handle one hook event or prepare a Vibe home.
/// Parameters: none; reads the command line and standard input.
/// Returns: 0 on success, 1 when the event or the configuration was refused.
fn main() -> ExitCode {
    let arguments: Vec<String> = std::env::args_os().skip(1).map(|word| word.to_string_lossy().into_owned()).collect();
    match vibe_hook::run(&arguments, &mut std::io::stdin().lock()) {
        Ok(reply) => {
            if let Some(reply) = reply {
                println!("{reply}");
            }
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("Vibe hook: {error}");
            ExitCode::FAILURE
        }
    }
}
