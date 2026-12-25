//! Focuses an agent terminal by badge number, arrow step, note or unread result.
//!
//! The shortcuts start it through the `acc-window-select` wrapper.

use acc_tools::window_select::grid::Direction;
use acc_tools::window_select::{active_window, center_pointer, current_desktop, focus, index, unviewed};
use acc_tools::{clock, pytext};
use std::process::ExitCode;

const MAX_NUMBER: i64 = 20;
const USAGE: &str = "usage: acc-window-select NUMBER
       acc-window-select --move {left,right,up,down}
       acc-window-select --note-id ID
       acc-window-select --next-unviewed
       acc-window-select --list

Focus the numbered ACC agent terminal of this workspace.

  NUMBER           badge number to focus (1..20)
  --move           move the selection one step from the focused terminal
  --note-id        focus the published terminal linked to this exact ACC note id
  --next-unviewed  focus the next finished, unopened task, clearing this workspace first
  --list           print the published numbering (number, window id, workspace, note id)";

/// What to do.
#[derive(PartialEq, Debug)]
enum Action {
    Help,
    List,
    Number(i64),
    Move(Direction),
    Note(String),
    NextUnviewed,
}

/// Read the command line.
///
/// Parameters: words - arguments after the program name.
/// Returns: the action, or a message for the user.
fn parse(words: &[String]) -> Result<Action, String> {
    let mut actions = Vec::new();
    let mut words = words.iter();
    while let Some(word) = words.next() {
        let (name, joined) = match word.split_once('=') {
            Some((name, value)) if name.starts_with("--") => (name, Some(value.to_string())),
            _ => (word.as_str(), None),
        };
        let mut value = || joined.clone().or_else(|| words.next().cloned()).ok_or(format!("{name} needs a value"));
        match name {
            "-h" | "--help" => return Ok(Action::Help),
            "--list" => actions.push(Action::List),
            "--next-unviewed" => actions.push(Action::NextUnviewed),
            "--note-id" => match value()? {
                // Callers may pass the empty ID of an agent without a note.
                id if id.is_empty() => {}
                id => actions.push(Action::Note(id)),
            },
            "--move" => actions.push(Action::Move(match value()?.as_str() {
                "left" => Direction::Left,
                "right" => Direction::Right,
                "up" => Direction::Up,
                "down" => Direction::Down,
                other => return Err(format!("unknown direction: {other}")),
            })),
            _ => match pytext::strip(word).parse() {
                Ok(number) if (1..=MAX_NUMBER).contains(&number) => actions.push(Action::Number(number)),
                Ok(number) => return Err(format!("window number out of range (1..{MAX_NUMBER}): {number}")),
                Err(_) => return Err(format!("not a window number: {word}")),
            },
        }
    }
    let one = "give one of a window number, --move, --note-id, --next-unviewed, --list";
    match actions.len() {
        1 => Ok(actions.remove(0)),
        _ => Err(one.into()),
    }
}

/// Carry out a focus action.
///
/// Parameters: action - what to focus.
/// Returns: whether a terminal was focused.
fn run(action: Action) -> bool {
    let folder = index::state_dir();
    let windows = index::read(&folder);
    if windows.is_empty() {
        eprintln!("no published window numbering; is the outline helper running?");
        return false;
    }
    match action {
        Action::Help | Action::List => true,
        Action::Number(number) => index::by_number(&windows, number, current_desktop()).is_some_and(focus),
        Action::Move(direction) => {
            index::by_direction(&windows, direction, active_window(), current_desktop()).is_some_and(focus)
        }
        Action::Note(id) => index::by_note(&windows, &id).is_some_and(|window| focus(window) && center_pointer(window)),
        Action::NextUnviewed => {
            let Some(desktop) = current_desktop() else { return false };
            let now = clock::now_micros() as f64 / 1e6;
            let tasks = unviewed::tasks(&folder, &windows, active_window(), now);
            let Some(task) = unviewed::next(&tasks, desktop) else { return false };
            let opened = focus(task.window) && center_pointer(task.window);
            if opened {
                unviewed::remember(&folder, task);
            }
            opened
        }
    }
}

/// Print the published numbers, sorted by workspace.
///
/// Parameters: none.
/// Returns: None.
fn list() {
    let mut windows = index::read(&index::state_dir());
    windows.sort_by_key(|window| (window.desktop.unwrap_or(0), window.number));
    for window in windows {
        let desktop = window.desktop.map_or("None".to_string(), |desktop| desktop.to_string());
        println!("{}\t{}\t{desktop}\t{}", window.number, window.id, window.note_id);
    }
}

/// Run the command.
///
/// Parameters: none; reads the command line.
/// Returns: 0 on success, 1 when no terminal was focused, 2 for a wrong command line.
fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    match parse(&words) {
        Ok(Action::Help) => println!("{USAGE}"),
        Ok(Action::List) => list(),
        Ok(action) => {
            if !run(action) {
                return ExitCode::FAILURE;
            }
        }
        Err(message) => {
            eprintln!("{USAGE}\n\nacc-window-select: {message}");
            return ExitCode::from(2);
        }
    }
    ExitCode::SUCCESS
}
