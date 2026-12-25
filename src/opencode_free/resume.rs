//! Sends a session's last prompt again once its free limit has reset.
//!
//! OpenCode shows a "Free limit reached" dialog and then waits for the user.
//! A pane and reset are handled once, and a different draft is left alone.

use super::{database_path, open, reading_path, WINDOW_SECONDS};
use crate::state::store;
use crate::tracker::{read_or_empty, rows, text, Object};
use crate::{pyjson, pytext};
use regex_lite::Regex;
use rusqlite::types::Value as Cell;
use rusqlite::{Error, OptionalExtension, Result};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::thread::sleep;
use std::time::Duration;

/// Where to look and whether to act.
pub struct Options {
    /// Database for every session; None uses each session's own.
    pub database: Option<PathBuf>,
    /// Tracker state directory.
    pub state: PathBuf,
    /// Report without sending keys.
    pub dry_run: bool,
}

/// Tell whether sessions may be continued automatically.
///
/// Parameters: none.
/// Returns: false only when ACC_OPENCODE_FREE_AUTOCONTINUE is 0.
pub fn enabled() -> bool {
    std::env::var("ACC_OPENCODE_FREE_AUTOCONTINUE").map_or(true, |value| value.trim() != "0")
}

/// Run one bounded tmux command.
///
/// Parameters: arguments - tmux arguments.
/// Returns: its output, or None when it failed.
fn tmux(arguments: &[&str]) -> Option<String> {
    let output = Command::new("timeout").args(["2", "tmux"]).args(arguments).output().ok()?;
    output.status.success().then(|| String::from_utf8_lossy(&output.stdout).into_owned())
}

/// Find the conversation a terminal shows.
///
/// Parameters: row - registry record.
/// Returns: the recorded session, else the one selected at launch, else empty text.
fn session_id(row: &Object) -> &str {
    let bound = ["runtime_session_id", "opencode_hook_session_id"].map(|key| pytext::strip(text(row, key)));
    if let Some(bound) = bound.into_iter().find(|id| !id.is_empty()) {
        return bound;
    }
    let mut selected = "";
    let command = row.get("launch_command").and_then(Value::as_array).map(Vec::as_slice).unwrap_or_default();
    let mut words = command.iter().skip(1).filter_map(Value::as_str);
    while let Some(word) = words.next() {
        let value = match word {
            "--" => break,
            "--prompt" => {
                words.next();
                continue;
            }
            "--session" | "-s" => words.next().unwrap_or_default(),
            _ => match word.strip_prefix("--session=").or_else(|| word.strip_prefix("-s=")) {
                Some(value) => value,
                None => continue,
            },
        };
        // Conflicting selectors do not name a conversation.
        if value.is_empty() || value.starts_with('-') || !selected.is_empty() && value != selected {
            return "";
        }
        selected = value;
    }
    pytext::strip(selected)
}

/// Read when a conversation's own refusal ends.
///
/// Parameters: path - database; session - conversation; shared - reset known for the account; now - epoch seconds.
/// Returns: the reset that passed within the last day, or None when nothing is due.
fn due_reset(path: &Path, session: &str, shared: &Object, now: f64) -> Option<f64> {
    let recent = |reset: &f64| (0.0..=WINDOW_SECONDS as f64).contains(&(now - reset));
    match refusal(path, session) {
        Ok(Some((Cell::Integer(created), Cell::Integer(delay)))) if created > 0 && delay >= 0 => {
            Some((created + delay) as f64 / 1000.0).filter(recent)
        }
        // Older databases do not say which refusal is still open.
        Err(error) if error.to_string().contains("no such column: s.time_") => ["last_reset_at", "resets_at"]
            .iter()
            .filter_map(|key| shared.get(*key)?.as_f64())
            .filter(|reset| *reset <= now)
            .reduce(f64::max)
            .filter(recent),
        _ => None,
    }
}

/// Read the refusal that ended a conversation's latest turn.
///
/// Parameters: path - database; session - conversation.
/// Returns: its time and delay, None when the turn ended otherwise, or the database error.
pub(crate) fn refusal(path: &Path, session: &str) -> Result<Option<(Cell, Cell)>> {
    if session.is_empty() {
        return Ok(None);
    }
    let last = open(path, Duration::from_millis(50))?
        .query_row(
            "SELECT m.type='idle' AND json_extract(m.data,'$.error.type') IS 'provider.free-limit', m.time_created, \
             json_extract(m.data,'$.error.retryAfterMs') \
             FROM session_message m JOIN session_v2 s ON s.id=m.session_id \
             WHERE m.session_id=?1 AND s.time_idle >= s.time_busy AND m.time_created >= s.time_busy \
             ORDER BY m.time_created DESC, m.rowid DESC LIMIT 1",
            [session],
            |row| Ok((row.get::<_, bool>(0)?, row.get(1)?, row.get(2)?)),
        )
        .optional()?;
    Ok(last.and_then(|(refused, created, delay)| refused.then_some((created, delay))))
}

/// Read a conversation's last prompt.
///
/// Parameters: path - database; session - conversation.
/// Returns: the prompt, empty when it is unknown.
fn last_prompt(path: &Path, session: &str) -> String {
    let read = open(path, Duration::from_millis(500)).and_then(|database| {
        database.query_row(
            "SELECT json_extract(data,'$.text') FROM session_message WHERE session_id=?1 AND type='user' \
             AND json_extract(data,'$.text') IS NOT NULL ORDER BY time_created DESC LIMIT 1",
            [session],
            |row| row.get(0),
        )
    });
    match read {
        Ok(prompt) => prompt,
        Err(Error::QueryReturnedNoRows) => String::new(),
        Err(error) => {
            eprintln!("cannot read the last prompt: {error}");
            String::new()
        }
    }
}

/// Read the unsent text above the composer's model line.
///
/// Parameters: pane - captured screen.
/// Returns: the draft, or empty text.
fn draft(pane: &str) -> String {
    let lines: Vec<&str> = pytext::lines(pane).map(pytext::strip).collect();
    let footer = lines.iter().rposition(|line| line.starts_with('┃') && line.contains(" · "));
    let above = &lines[..footer.unwrap_or_default()];
    let start = above.iter().rposition(|line| !line.starts_with('┃')).map_or(0, |index| index + 1);
    let text: Vec<&str> = above[start..].iter().map(|line| pytext::strip(&line['┃'.len_utf8()..])).collect();
    pytext::strip(&text.join("\n")).to_string()
}

/// Close the dialog and send a prompt.
///
/// Parameters: name - tmux session; prompt - text to type, or None to submit the draft already there.
/// Returns: whether tmux accepted every key.
fn send(name: &str, prompt: Option<&str>) -> bool {
    let target = format!("={name}:0.0");
    let typed = prompt.map(|prompt| [vec!["Escape"], vec!["-l", "--", prompt]]);
    let steps = typed.into_iter().flatten().chain([vec!["Enter"]]);
    steps.into_iter().all(|keys| {
        let accepted = tmux(&[&["send-keys", "-t", &target], &keys[..]].concat()).is_some();
        sleep(Duration::from_millis(300));
        accepted
    })
}

/// Replace the record of handled resets.
///
/// Parameters: path - state file; handled - last reset by terminal.
/// Returns: whether it was written.
fn save(path: &Path, handled: &Object) -> bool {
    let text = pyjson::dumps(&Value::Object(handled.clone()), Some(1), true) + "\n";
    let written = store::replace(path, &path.with_extension("tmp"), &text);
    if let Err(error) = &written {
        eprintln!("cannot save {}: {error}", path.display());
    }
    written.is_ok()
}

/// Check every OpenCode terminal once.
///
/// Parameters: options - where to look; now - epoch seconds.
/// Returns: one record for each terminal that is due.
pub fn check(options: &Options, now: f64) -> Vec<Value> {
    let dialog = Regex::new("(?i)Free (?:usage )?limit reached|You['’]ve used today's free messages").expect("fixed pattern");
    let registry = read_or_empty(&options.state.join("sessions/registry.json"));
    let shared = read_or_empty(&reading_path(None));
    let path = options.state.join("opencode_free_continue.json");
    let mut handled = read_or_empty(&path);
    let mut actions = Vec::new();
    for (_, row) in rows(&registry, "sessions") {
        let name = text(row, "tmux_name");
        if !name.starts_with("acc-opencode-") || !text(row, "kind").trim().eq_ignore_ascii_case("opencode") {
            continue;
        }
        let home = row.get("launch_env").and_then(|env| env.get("XDG_DATA_HOME")).and_then(Value::as_str);
        let database = options.database.clone().unwrap_or_else(|| database_path(home.unwrap_or_default()));
        let session = session_id(row);
        let Some(reset) = due_reset(&database, session, &shared, now).map(|reset| reset as i64) else { continue };
        let known = handled.get(name).and_then(Value::as_object);
        if known.is_some_and(|known| known.get("resets_at") == Some(&json!(reset)) && known.contains_key("sent_at")) {
            continue;
        }
        let Some(pane) = tmux(&["capture-pane", "-p", "-t", &format!("={name}:"), "-S", "-40"]) else { continue };
        if !dialog.is_match(&pane) {
            continue;
        }
        let (prompt, draft) = (last_prompt(&database, session), draft(&pane));
        if !draft.is_empty() && draft != pytext::strip(&prompt) {
            continue;
        }
        let typed = draft.is_empty().then_some(prompt.as_str());
        let mut sent = !options.dry_run && !pytext::strip(&prompt).is_empty();
        if sent {
            // Recorded first: a state file that cannot be written must not repeat the prompt.
            handled.insert(name.to_string(), json!({"resets_at": reset, "sent_at": now}));
            sent = save(&path, &handled) && send(name, typed);
            if !sent {
                handled.remove(name);
                save(&path, &handled);
            }
        }
        actions.push(json!({"tmux_name": name, "resets_at": reset, "sent": sent, "dry_run": options.dry_run,
                            "prompt_length": prompt.chars().count()}));
    }
    actions
}
