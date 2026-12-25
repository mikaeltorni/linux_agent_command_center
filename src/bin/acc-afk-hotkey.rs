//! Chooses and saves the shortcut of the AFK agent status window for the installer.

use acc_tools::afk_hotkey::{default_binding, persist, resolve, used_letters};
use acc_tools::state::state_dir;
use std::process::ExitCode;

const USAGE: &str = "usage: acc-afk-hotkey COMMAND
  scan             print each letter in use with Super, one per line
  default          print the closest free shortcut
  resolve          print the shortcut to register: ACC_AFK_STATUS_HOTKEY, else the saved one, else the default
  persist BINDING  save a shortcut, such as '<Super>f' or 'super+f'";

/// Run one command.
///
/// Parameters: none; reads the command line and the environment.
/// Returns: 0 on success, 1 when no shortcut can be used, 2 for a wrong command line.
fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    let settings = state_dir().join("settings.json");
    let answer = match words.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["-h" | "--help"] => Ok(USAGE.to_string()),
        ["scan"] => Ok(used_letters().into_iter().collect::<Vec<_>>().join("\n")),
        ["default"] => default_binding(&used_letters()),
        ["resolve"] => {
            let requested = std::env::var("ACC_AFK_STATUS_HOTKEY").unwrap_or_default();
            resolve(&requested, &settings, used_letters)
        }
        ["persist", binding] => persist(&settings, binding),
        _ => {
            eprintln!("{USAGE}");
            return ExitCode::from(2);
        }
    };
    match answer {
        Ok(text) => {
            if !text.is_empty() {
                println!("{text}");
            }
            ExitCode::SUCCESS
        }
        Err(message) => {
            eprintln!("acc-afk-hotkey: {message}");
            ExitCode::FAILURE
        }
    }
}
