//! Read and update tmux and outer terminal titles for registered sessions.
use super::titles::{clean, collapse};
use crate::process::output_within;
use crate::pytext::{split_lines, strip, UnicodeVersion};
use serde::Deserialize;
use std::collections::BTreeMap;
use std::process::Command;
use std::time::Duration;

const TMUX_WAIT: Duration = Duration::from_secs(2);

/// Group the tab-separated tmux inventory without guessing missing fields.
/// Parameters: payload - session, process ID and tty rows from list-clients.
/// Returns: clients in tmux order for each exact session.
pub(super) fn clients(payload: &str) -> BTreeMap<&str, Vec<(i64, &str)>> {
    eprintln!("payload=<redacted client inventory>");
    let mut result = BTreeMap::new();
    for line in split_lines(payload) {
        let mut fields = line.split('\t').map(strip);
        if let (Some(name), Some(pid), Some(tty), None) =
            (fields.next(), fields.next(), fields.next(), fields.next())
        {
            if let (false, Ok(pid)) = (name.is_empty(), pid.parse::<i64>()) {
                result.entry(name).or_insert_with(Vec::new).push((pid, tty));
            }
        }
    }
    eprintln!("result={result:?}");
    result
}

/// Rename the tmux window after disabling automatic replacement of its title.
/// Parameters: name - target session; title - proposed window name; version - Python character tables.
/// Returns: None.
pub(super) fn rename(name: &str, title: &str, version: UnicodeVersion) {
    eprintln!("name={name} title=<redacted> version={version:?}");
    let title = clean(title, 255, version);
    if !title.is_empty() {
        let _ = output_within(
            Command::new("tmux").args(["set-option", "-t", name, "automatic-rename", "off"]),
            TMUX_WAIT,
        );
        let _ = output_within(
            Command::new("tmux").args(["rename-window", "-t", name, &title]),
            TMUX_WAIT,
        );
    }
    eprintln!("None");
}

/// Read the displayed title, preserving exact tmux selectors.
/// Parameters: name - target session or window selector.
/// Returns: normalized title or empty text if unavailable.
pub(super) fn current(name: &str) -> String {
    eprintln!("name={name}");
    let name = strip(name);
    let result = if name.is_empty() {
        String::new()
    } else {
        output_within(
            Command::new("tmux").args(["display-message", "-p", "-t", name, "#{window_name}"]),
            TMUX_WAIT,
        )
        .map(|bytes| collapse(&String::from_utf8_lossy(&bytes)))
        .unwrap_or_default()
    };
    eprintln!("result=<redacted title>");
    result
}

#[derive(Deserialize)]
pub struct Kitty {
    title: String,
    window: String,
    address: String,
    kitten: String,
}

/// Address the silent kitten to the client that owns the outer window.
/// Parameters: settings - title, window ID, optional socket and installed kitten path.
/// Returns: remote-control arguments, empty when no Kitty window is identified.
pub(super) fn kitty(settings: Kitty) -> Vec<String> {
    eprintln!("settings=<redacted Kitty client>");
    let title = collapse(&settings.title);
    let window = strip(&settings.window);
    let address = strip(&settings.address);
    let mut result = Vec::new();
    if !title.is_empty() && !window.is_empty() {
        result.extend(["kitty".to_owned(), "@".to_owned()]);
        if !address.is_empty() {
            result.extend(["--to".into(), address.into()]);
        }
        result.extend([
            "kitten".into(),
            "--match".into(),
            format!("id:{window}"),
            settings.kitten,
            title,
        ]);
    }
    eprintln!("result=<redacted Kitty command>");
    result
}

/// Fall back to the terminal title escape after a remote-control failure.
/// Parameters: tty - client terminal path; title - sanitized window title.
/// Returns: whether the terminal accepted the escape sequence.
pub(super) fn write_tty(tty: &str, title: &str) -> bool {
    eprintln!("tty={tty} title=<redacted>");
    let title = collapse(title);
    let result = !tty.is_empty()
        && !title.is_empty()
        && std::fs::write(tty, format!("\x1b]2;{title}\x07")).is_ok();
    eprintln!("{result}");
    result
}
