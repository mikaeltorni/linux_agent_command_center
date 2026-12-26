//! Hides the terminals of agents that reached their limit. The `acc-rate-limit-windows` shortcut runs it.

use acc_tools::limited_windows::{hide, show, watch};
use acc_tools::state::{expand_home, home_dir, state_dir};
use std::io;
use std::path::PathBuf;
use std::process::ExitCode;

const HELP: &str = "usage: acc-rate-limit-windows [-h] [--state-root STATE_ROOT] {hide,show,watch}

Hide ACC agent terminals whose harness is rate limited and bring them back tiled when the limit window is over.

commands:
  hide                 Minimize every rate-limited agent terminal.
  show [--when-ready]  Restore hidden agent terminals and tile them.
                       --when-ready: only those whose rate limit window is already over.
  watch                Restore hidden terminals as their rate limits expire.

options:
  -h, --help               show this help message and exit
  --state-root STATE_ROOT  Tracker state directory override (defaults to the ACC state dir).";

/// What the command line asks for.
#[derive(Clone, Copy)]
enum Action {
    Missing,
    Help,
    Hide,
    Show,
    Watch,
}

/// Read the command line.
///
/// Parameters: words - arguments after the program name.
/// Returns: the action, whether only ended limits count and the state directory, or a message.
fn parse(words: impl Iterator<Item = String>) -> Result<(Action, bool, PathBuf), String> {
    let (mut action, mut when_ready, mut root) = (Action::Missing, false, state_dir());
    let mut words = words;
    while let Some(word) = words.next() {
        match (word.as_str(), action) {
            ("-h" | "--help", _) => return Ok((Action::Help, false, root)),
            ("hide", Action::Missing) => action = Action::Hide,
            ("show", Action::Missing) => action = Action::Show,
            ("watch", Action::Missing) => action = Action::Watch,
            ("--when-ready", Action::Show) => when_ready = true,
            ("--state-root", Action::Missing) => {
                root = expand_home(&words.next().ok_or("argument --state-root: expected one argument")?, &home_dir());
            }
            (word, Action::Missing) if word.starts_with("--state-root=") => root = expand_home(&word["--state-root=".len()..], &home_dir()),
            _ => return Err(format!("unrecognized arguments: {word}")),
        }
    }
    Ok((action, when_ready, root))
}

/// Run the command.
///
/// Parameters: none; reads the command line.
/// Returns: 0 on success, 1 after an error, 2 for a wrong or missing command.
fn main() -> ExitCode {
    let (action, when_ready, root) = match parse(std::env::args().skip(1)) {
        Ok(parsed) => parsed,
        Err(message) => {
            eprintln!("{HELP}\nacc-rate-limit-windows: error: {message}");
            return ExitCode::from(2);
        }
    };
    let waiting = |name: &str, (count, waiting): (usize, usize)| println!("{name}={count}\nwaiting={waiting}");
    let done: io::Result<()> = match action {
        Action::Help | Action::Missing => {
            println!("{HELP}");
            return if matches!(action, Action::Help) { ExitCode::SUCCESS } else { ExitCode::from(2) };
        }
        Action::Hide => hide(&root).map(|counts| waiting("hidden", counts)),
        Action::Show => show(&root, when_ready).map(|counts| waiting("restored", counts)),
        Action::Watch => watch(&root).map(|count| println!("restored={count}")),
    };
    done.map_or_else(
        |error| {
            eprintln!("acc-rate-limit-windows: {error}");
            ExitCode::FAILURE
        },
        |()| ExitCode::SUCCESS,
    )
}
