//! Reads the daily Vibe tokens of the Mistral web console.
use acc_tools::pyjson;
use acc_tools::state::{expand_home, home_dir, state_dir};
use acc_tools::token_usage::vibe::settings;
use acc_tools::vibe_admin::{self, HISTORY_DAYS};
use std::process::ExitCode;

const USAGE: &str = "usage: acc-vibe-usage [-h] [--refresh | --login] [--daily] [--force] [--state-dir STATE_DIR] [--days-back DAYS_BACK]";
const HELP: &str = "
Read Vibe tokens from the Mistral admin usage page. Prints the saved state.

options:
  -h, --help            show this help message and exit
  --refresh             run the scrape now (every 5 minutes, 15 after failure, unless --force)
  --login               open Chrome to sign in, then refresh
  --daily               print only the tokens by day; do nothing when the console is switched off
  --force               bypass the refresh interval
  --state-dir STATE_DIR
  --days-back DAYS_BACK";

/// What to do.
enum Action {
    Show,
    Refresh,
    Login,
    Help,
}

/// Read the command line and run it.
/// Parameters: words - arguments after the program name.
/// Returns: whether it worked, or a message about wrong arguments.
fn run(words: impl Iterator<Item = String>) -> Result<bool, String> {
    let (mut action, mut daily, mut force, mut folder, mut days) = (Action::Show, false, false, state_dir(), HISTORY_DAYS);
    let mut words = words;
    while let Some(word) = words.next() {
        let (name, joined) = match word.split_once('=') {
            Some((name, value)) => (name, Some(value.to_string())),
            None => (word.as_str(), None),
        };
        match (name, &joined) {
            ("-h" | "--help", None) => action = Action::Help,
            ("--refresh", None) => action = Action::Refresh,
            ("--login", None) => action = Action::Login,
            ("--daily", None) => daily = true,
            ("--force", None) => force = true,
            ("--state-dir" | "--days-back", _) => {
                let value = joined.clone().or_else(|| words.next()).ok_or(format!("argument {name}: expected one argument"))?;
                if name == "--state-dir" {
                    folder = expand_home(&value, &home_dir());
                } else {
                    days = value.parse().map_err(|_| format!("argument --days-back: invalid int value: '{value}'"))?;
                }
            }
            _ => return Err(format!("unrecognized arguments: {word}")),
        }
    }
    if daily && !settings().1 && !matches!(action, Action::Help | Action::Login) {
        println!("{{}}");
        return Ok(true);
    }
    let state = match action {
        Action::Help => {
            println!("{USAGE}\n{HELP}");
            return Ok(true);
        }
        Action::Login => return Ok(vibe_admin::login(&folder)),
        Action::Show => vibe_admin::load(&folder),
        Action::Refresh => match vibe_admin::refresh(&folder, force, days) {
            Ok(state) => state,
            Err(error) => {
                eprintln!("Cannot save Vibe admin usage state in {}: {error}", folder.display());
                return Ok(false);
            }
        },
    };
    if daily {
        println!("{}", serde_json::json!(state.daily));
        return Ok(state.error.is_none());
    }
    let mut fields: Vec<_> = serde_json::json!(state).as_object().cloned().unwrap_or_default().into_iter().collect();
    fields.sort_by(|left, right| left.0.cmp(&right.0));
    println!("{}", pyjson::dumps(&serde_json::Value::Object(fields.into_iter().collect()), Some(2), true));
    Ok(state.error.is_none())
}

/// Run the command.
/// Parameters: none; reads the command line.
/// Returns: 0 on success, 1 after a failed read or login, 2 for wrong arguments.
fn main() -> ExitCode {
    match run(std::env::args().skip(1)) {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(message) => {
            eprintln!("{USAGE}\nacc-vibe-usage: error: {message}");
            ExitCode::from(2)
        }
    }
}
