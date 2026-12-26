//! Commands that change the agent table, the local queue or the speech settings.

use super::settings::{self, Setting};
use super::{now, queue, text, Object, Tracker};
use crate::quota::{self, refresh};
use crate::state::{find_program, home_dir};
use serde_json::{json, Value};
use std::io;
use std::path::PathBuf;
use std::process::{self, Stdio};

const FINISHED: [&str; 3] = ["done", "failed", "cancelled"];
const RETRYABLE: [&str; 3] = ["failed", "cancelled", "done"];
/// Longest prompt in the queue list, in characters.
const PROMPT_WIDTH: usize = 90;

/// One command with its values.
#[derive(Debug, PartialEq)]
pub enum Command {
    QueueList,
    QueueCancel(String),
    QueueRetry(String),
    QueueClearDone,
    SetChildPid { token: String, pid: i64 },
    CancelShutdown,
    Reset,
    Start(super::start::Start),
    Status,
    CodexSelect { id: i64 },
    WindowWait(String),
    QueueWorker,
    SessionsList { plain: bool },
    VibeLogin,
    ProcessPendingInterrupts { delay: f64 },
    /// Store the statistics of an LM Studio log line from standard input.
    LmstudioLog,
    LmstudioStatus,
    LatestSession { kind: String, cwd: String, home: String },
    Setting(Setting),
    ModelStatus { raw: bool },
    /// Start idle quota windows: every one now, or only those of accounts nobody uses.
    RateLimitStart { automatic: bool },
    /// Arguments for `agent-tts`. A setting shows the answer and returns the status of the engine.
    Speech { arguments: Vec<String>, setting: bool },
}

impl Command {
    /// Read a complete command line.
    ///
    /// Parameters: words - arguments after the program name.
    /// Returns: the command, or None when the Python program must read the line.
    pub fn parse(words: &[&str]) -> Option<Command> {
        eprintln!("words=<redacted command>");
        let result = (|| {
            let (name, rest) = words.split_first()?;
            let parsed = match (*name, rest) {
                ("queue", ["list"]) => Command::QueueList,
                ("queue", ["clear-done"]) => Command::QueueClearDone,
                ("queue", ["cancel", id]) if positional(id) => Command::QueueCancel(id.to_string()),
                ("queue", ["retry", id]) if positional(id) => Command::QueueRetry(id.to_string()),
                ("cancel-shutdown", []) => Command::CancelShutdown,
                ("reset", []) => Command::Reset,
                ("start", _) => Command::Start(super::start::parse(rest)?),
                ("status", []) => Command::Status,
                ("codex-select", [id]) => Command::CodexSelect { id: id.parse().ok()? },
                ("w", [selector]) if positional(selector) => Command::WindowWait((*selector).to_string()),
                ("queue-worker", []) => Command::QueueWorker,
                ("sessions", ["list", flags @ ..]) if flags.iter().all(|word| *word == "--plain") => {
                    Command::SessionsList { plain: !flags.is_empty() }
                }
                ("vibe-login", []) => Command::VibeLogin,
                ("process-pending-qwen-interrupts", _) => Command::ProcessPendingInterrupts { delay: delay(rest)? },
                ("lmstudio-log", []) => Command::LmstudioLog,
                ("latest-session-id", _) => {
                    let [kind, cwd, home] = options(rest, ["--kind", "--cwd", "--codex-home"])?;
                    let kind = kind.unwrap_or_else(|| "qwen".into());
                    if !matches!(kind.as_str(), "codex" | "qwen" | "api" | "openrouter" | "nvidia") {
                        return None;
                    }
                    Command::LatestSession { kind, cwd: cwd.unwrap_or_default(), home: home.unwrap_or_default() }
                }
                ("lmstudio-status", []) => Command::LmstudioStatus,
                ("model-status", flags) if flags.iter().all(|word| *word == "--json") => {
                    Command::ModelStatus { raw: !flags.is_empty() }
                }
                ("s", rest) if rest.iter().all(|word| matches!(*word, "-nn" | "--automatic")) => {
                    Command::RateLimitStart { automatic: rest.contains(&"--automatic") }
                }
                ("set-child-pid", _) => {
                    let [token, pid] = options(rest, ["--token", "--pid"])?;
                    Command::SetChildPid { token: token?, pid: pid?.parse().ok()? }
                }
                ("speed" | "sp", _) => setting("speed", rest)?,
                ("volume" | "vol", _) => setting("volume", rest)?,
                ("silent" | "sil", _) => silent(rest)?,
                ("voice", _) => {
                    let muted = rest.contains(&"--no-play");
                    let rest: Vec<&str> = rest.iter().copied().filter(|word| *word != "--no-play").collect();
                    let [text, voice, home] = options(&rest, ["--text", "--voice", "--codex-home"])?;
                    let text = spoken_numbers(&text?);
                    let mut arguments = strings(&["voice", "--text", &text, "--voice", &voice?, "--codex-home", &home?]);
                    arguments.extend(muted.then(|| "--no-play".into()));
                    Command::Speech { arguments, setting: false }
                }
                ("clarify", _) => {
                    let names = ["--voice", "--codex-home", "--project-name", "--project-path", "--task-description", "--question"];
                    let [voice, home, name, path, _, _] = options(rest, names)?;
                    let (name, path) = (name.unwrap_or_default(), path.unwrap_or_default());
                    let arguments = ["clarify", "--voice", &voice?, "--codex-home", &home?, "--project-name", &name, "--project-path", &path];
                    Command::Speech { arguments: strings(&arguments), setting: false }
                }
                _ => Command::Setting(Setting::parse(words)?),
            };
            Some(parsed)
        })();
        eprintln!("result=<redacted command> supported={}", result.is_some());
        result
    }
}

/// Copy words.
///
/// Parameters: words - texts.
/// Returns: owned texts.
fn strings(words: &[&str]) -> Vec<String> {
    words.iter().map(|word| word.to_string()).collect()
}

/// Tell whether a word cannot be an option.
///
/// Parameters: word - argument.
/// Returns: whether it is a plain value.
fn positional(word: &str) -> bool {
    !word.starts_with('-')
}

/// Read options that take a value, as `--name value` or `--name=value`.
///
/// Parameters: words - arguments; names - accepted options.
/// Returns: the last value of each option, or None for any other word.
pub(crate) fn options<const N: usize>(words: &[&str], names: [&str; N]) -> Option<[Option<String>; N]> {
    let mut values = [const { None }; N];
    let mut words = words.iter();
    while let Some(word) = words.next() {
        let (name, value) = match word.split_once('=') {
            Some((name, value)) => (name, value),
            None => (*word, *words.next().filter(|value| positional(value))?),
        };
        values[names.iter().position(|known| *known == name)?] = Some(value.to_string());
    }
    Some(values)
}

/// Read the optional cleanup delay.
///
/// Parameters: words - arguments after the command name.
/// Returns: the last delay in seconds, or None for malformed arguments.
fn delay(words: &[&str]) -> Option<f64> {
    eprintln!("words=<redacted delay arguments>");
    let mut words = words.iter();
    let mut result = 0.0;
    while let Some(word) = words.next() {
        let value = match word.split_once('=') {
            Some(("--delay", value)) => value,
            None if *word == "--delay" => *words.next()?,
            _ => return None,
        };
        result = value.parse().ok()?;
    }
    eprintln!("result={result}");
    Some(result)
}

/// Read a speech setting.
///
/// Parameters: name - setting; words - optional new value.
/// Returns: the command, or None for other arguments.
fn setting(name: &str, words: &[&str]) -> Option<Command> {
    let value = match words {
        [] => None,
        [value] if positional(value) => Some(*value),
        _ => return None,
    };
    Some(Command::Speech { arguments: strings(&[&[name], value.as_slice()].concat()), setting: true })
}

/// Read the mute command.
///
/// Parameters: words - optional action, then options.
/// Returns: the command, or None for other arguments.
fn silent(words: &[&str]) -> Option<Command> {
    let (action, rest) = match words {
        [action @ ("on" | "off" | "toggle" | "status"), rest @ ..] => (*action, rest),
        _ => ("toggle", words),
    };
    let [voice, home] = options(rest, ["--voice", "--codex-home"])?;
    let voice = voice.unwrap_or_else(|| std::env::var("CODEX__TTS_VOICE").unwrap_or_else(|_| "af_sky".into()));
    let home = home.unwrap_or_else(|| {
        std::env::var("CODEX_HOME").unwrap_or_else(|_| home_dir().join(".codex").display().to_string())
    });
    let arguments = strings(&["silent", action, "--voice", &voice, "--codex-home", &home]);
    Some(Command::Speech { arguments, setting: true })
}

/// Write "6.2" as "6 point 2", which the voices read correctly.
///
/// Parameters: text - words to speak.
/// Returns: the text with spoken decimal points.
fn spoken_numbers(text: &str) -> String {
    let letters: Vec<char> = text.chars().collect();
    let digit = |index: Option<usize>| index.and_then(|index| letters.get(index)).is_some_and(|letter| letter.is_numeric());
    letters.iter().enumerate().map(|(index, letter)| {
        let inside = *letter == '.' && digit(index.checked_sub(1)) && digit(Some(index + 1));
        if inside { " point ".to_string() } else { letter.to_string() }
    }).collect()
}

/// Run a command.
///
/// Parameters: tracker - files and log; command - what to do.
/// Returns: the exit status.
pub fn run(tracker: &Tracker, command: Command) -> u8 {
    eprintln!("tracker=<redacted> command=<redacted>");
    let done = match command {
        Command::Speech { arguments, setting } => Ok(speak(tracker, &arguments, setting)),
        Command::QueueList => list(tracker),
        Command::QueueCancel(id) => cancel(tracker, &id),
        Command::QueueRetry(id) => retry(tracker, &id),
        Command::QueueClearDone => clear_done(tracker),
        Command::SetChildPid { token, pid } => set_child_pid(tracker, &token, pid),
        Command::CancelShutdown => cancel_shutdown(tracker),
        Command::Reset => reset(tracker),
        Command::Start(start) => super::start::run(tracker, &start),
        Command::Status => super::status::show(tracker),
        Command::CodexSelect { id } => Ok(super::accounts::select(tracker, id)),
        Command::WindowWait(selector) => Ok(super::windows::wait(tracker, &selector)),
        Command::QueueWorker => Ok(super::worker::run()),
        Command::SessionsList { plain } => super::sessions::list(tracker, plain),
        Command::VibeLogin => Ok(super::vibe::login(tracker)),
        Command::ProcessPendingInterrupts { delay } => super::status::process_pending(tracker, delay),
        Command::LmstudioLog => lmstudio_log(tracker),
        Command::LatestSession { kind, cwd, home } => Ok(super::latest::show(&kind, &cwd, &home)),
        Command::LmstudioStatus => super::lmstudio::show(tracker),
        Command::Setting(setting) => settings::run(tracker, setting),
        Command::RateLimitStart { automatic } => start_windows(tracker, automatic),
        Command::ModelStatus { raw } => Ok(super::model_status::show(&tracker.root, raw)),
    };
    let status = done.unwrap_or_else(|error| {
        eprintln!("Cannot run the command: {error}");
        1
    });
    eprintln!("result={status}");
    status
}

/// Show the local queue without items whose program ended.
///
/// Parameters: tracker - files and log.
/// Returns: status 0, or the file error.
fn list(tracker: &Tracker) -> io::Result<u8> {
    eprintln!("tracker=<redacted>");
    let mut lines = String::new();
    tracker.update(|state| {
        let changed = !queue::cancel_orphans(tracker, state).is_empty();
        for item in items(state) {
            let prompt = text(item, "prompt");
            let short: String = prompt.chars().take(PROMPT_WIDTH - 3).collect();
            let prompt = if prompt.chars().count() > PROMPT_WIDTH { short + "..." } else { prompt.into() };
            let [id, status, project, created] = ["id", "status", "project_name", "created_at"].map(|key| shown(item.get(key).unwrap_or(&Value::Null)));
            lines += &format!("- {id} [{status}] {project} {created}\n  {prompt}\n");
        }
        changed
    })?;
    print!("{}", if lines.is_empty() { "Local queue is empty.\n" } else { &lines });
    eprintln!("result=0");
    Ok(0)
}

/// Read the queue items.
///
/// Parameters: state - agent table.
/// Returns: the items in queue order.
fn items(state: &Object) -> impl Iterator<Item = &Object> {
    state.get("qwen_queue").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object)
}

/// Write a field for people, as the Python program does.
///
/// Parameters: value - JSON value.
/// Returns: its text, `None` for null.
pub(super) fn shown(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        Value::Null => "None".into(),
        other => other.to_string(),
    }
}

/// Store the model statistics of one LM Studio log line. Other lines are ignored.
///
/// Parameters: tracker - tracker files and log.
/// Returns: status 0, or the first read or file error.
fn lmstudio_log(tracker: &Tracker) -> io::Result<u8> {
    let line = io::read_to_string(io::stdin())?;
    if line.is_empty() {
        return Ok(0);
    }
    let data: Value = serde_json::from_str(&line)?;
    let payload = &data["data"];
    let (Some("llm.prediction.output"), Some(model), Some(stats)) =
        (payload["type"].as_str(), payload["modelIdentifier"].as_str().filter(|id| !id.is_empty()), payload["stats"].as_object())
    else {
        return Ok(0);
    };
    tracker.update(|state| {
        let models = state.entry("lmstudio").or_insert_with(|| json!({}));
        let Some(models) = models.as_object_mut() else { return false };
        let entry = models.entry(model).or_insert_with(|| json!({}));
        let Some(entry) = entry.as_object_mut() else { return false };
        entry.extend(stats.clone());
        entry.insert("updated_at".into(), now().into());
        entry.insert("modelIdentifier".into(), model.into());
        true
    })?;
    Ok(0)
}

/// Change the first item that has an identifier and one of the statuses.
///
/// Parameters: tracker - files; id - item; statuses - accepted statuses; change - edit of the item.
/// Returns: the status before the edit, None without such an item, or the file error.
fn edit(tracker: &Tracker, id: &str, statuses: &[&str], change: impl FnOnce(&mut Object)) -> io::Result<Option<String>> {
    let mut before = None;
    tracker.update(|state| {
        let queue = state.get_mut("qwen_queue").and_then(Value::as_array_mut);
        let mut items = queue.into_iter().flatten().filter_map(Value::as_object_mut);
        let Some(item) = items.find(|item| text(item, "id") == id && statuses.contains(&text(item, "status"))) else {
            return false;
        };
        before = Some(text(item, "status").to_string());
        change(item);
        true
    })?;
    Ok(before)
}

/// Cancel an item that has not started.
///
/// Parameters: tracker - files and log; id - item.
/// Returns: 0, or 1 without such an item, or the file error.
fn cancel(tracker: &Tracker, id: &str) -> io::Result<u8> {
    let found = edit(tracker, id, &["queued"], |item| {
        item.insert("status".into(), json!("cancelled"));
        item.insert("finished_at".into(), json!(now()));
    })?;
    if found.is_none() {
        eprintln!("No queued item found for {id}.");
        return Ok(1);
    }
    tracker.log.add(&format!("queue cancel {id}"));
    println!("Cancelled {id}.");
    Ok(0)
}

/// Queue a finished item again.
///
/// Parameters: tracker - files and log; id - item.
/// Returns: 0, or 1 without such an item, or the file error.
fn retry(tracker: &Tracker, id: &str) -> io::Result<u8> {
    let found = edit(tracker, id, &RETRYABLE, |item| {
        item.insert("status".into(), json!("queued"));
        for key in ["started_at", "finished_at", "token"] {
            item.insert(key.into(), Value::Null);
        }
    })?;
    let Some(before) = found else {
        eprintln!("No retryable item found for {id}.");
        return Ok(1);
    };
    tracker.log.add(&format!("queue retry {id} previous_status={before}"));
    println!("Requeued {id}.");
    Ok(0)
}

/// Remove finished items.
///
/// Parameters: tracker - files and log.
/// Returns: status 0, or the file error.
fn clear_done(tracker: &Tracker) -> io::Result<u8> {
    let mut removed = 0;
    tracker.update(|state| {
        if let Some(queue) = state.get_mut("qwen_queue").and_then(Value::as_array_mut) {
            let before = queue.len();
            queue.retain(|item| !item["status"].as_str().is_some_and(|status| FINISHED.contains(&status)));
            removed = before - queue.len();
        }
        removed > 0
    })?;
    tracker.log.add(&format!("queue clear done removed={removed}"));
    println!("Removed {removed} completed queue item(s).");
    Ok(0)
}

/// Store the process that a launcher started.
///
/// Parameters: tracker - files and log; token - agent; pid - child process.
/// Returns: 0, or 1 for an unknown agent, or the file error.
fn set_child_pid(tracker: &Tracker, token: &str, pid: i64) -> io::Result<u8> {
    let mut entry = None;
    tracker.update(|state| {
        let Some(agent) = state.get_mut("agents").and_then(|agents| agents.get_mut(token)).and_then(Value::as_object_mut) else {
            return false;
        };
        agent.insert("child_pid".into(), json!(pid));
        let [kind, label, wrapper] = ["kind", "label", "pid"].map(|key| shown(agent.get(key).unwrap_or(&Value::Null)));
        entry = Some(format!("child pid {kind} {label} wrapper={wrapper} child={pid}"));
        true
    })?;
    let Some(entry) = entry else { return Ok(1) };
    tracker.log.add(&entry);
    Ok(0)
}

/// Drop a requested shutdown.
///
/// Parameters: tracker - files and log.
/// Returns: status 0, or the file error.
fn cancel_shutdown(tracker: &Tracker) -> io::Result<u8> {
    tracker.update(|state| {
        state.insert("shutdown_requested".into(), json!(false));
        state.insert("shutdown_requested_at".into(), Value::Null);
        true
    })?;
    tracker.log.add("shutdown cancelled");
    println!("Shutdown request cancelled.");
    Ok(0)
}

/// Forget all agents and queue items. This is also the way out of a damaged table.
///
/// Parameters: tracker - files and log.
/// Returns: status 0, or the file error.
fn reset(tracker: &Tracker) -> io::Result<u8> {
    eprintln!("tracker={}", tracker.root.display());
    let (mut agents, mut queued) = (0, 0);
    tracker.edit_table(true, |state| {
        agents = state.get("agents").and_then(Value::as_object).map_or(0, |agents| agents.len());
        queued = state.get("qwen_queue").and_then(Value::as_array).map_or(0, Vec::len);
        for (key, value) in [
            ("agents", json!({})), ("qwen_queue", json!([])), ("pending_qwen_interrupts", json!({})),
            ("shutdown_requested", json!(false)), ("shutdown_requested_at", Value::Null),
            ("session_watch_initialized", json!(false)), ("session_offsets", json!({})), ("session_context", json!({})),
            ("all_done_since", Value::Null), ("all_done_announced", json!(false)),
        ] {
            state.insert(key.into(), value);
        }
        true
    })?;
    tracker.log.add(&format!("state reset agents={agents} queue={queued}"));
    println!("Tracker reset. Cleared {agents} tracked session(s) and {queued} queue item(s); shutdown is not armed.");
    eprintln!("reset=Ok(0)");
    Ok(0)
}

/// Run the speech engine and wait for it.
///
/// Parameters: tracker - files and log; arguments - command line of the engine; setting - show the answer.
/// Returns: the engine status for a setting; 0 for speech and without an engine.
fn speak(tracker: &Tracker, arguments: &[String], setting: bool) -> u8 {
    let Some(engine) = engine() else {
        tracker.log.add("agent-tts not installed; skipping speech delegation");
        return 0;
    };
    let mut command = process::Command::new(engine);
    command.args(arguments).env("ACC_TRACKER_STATE_DIR", &tracker.root);
    if arguments[0] == "silent" {
        command.env("ATTS_ANNOUNCE_WORKSPACE", "0");
    }
    if !setting {
        command.stdout(Stdio::null()).stderr(Stdio::null());
    }
    match command.status() {
        // A signal has no code; Python reported its negative number, which the shell sees modulo 256.
        Ok(status) if setting => {
            use std::os::unix::process::ExitStatusExt;
            status.code().unwrap_or_else(|| -status.signal().unwrap_or(1)) as u8
        }
        Ok(_) => 0,
        Err(error) => {
            tracker.log.add(&format!("agent-tts launch failed: {error}"));
            0
        }
    }
}

/// Start idle quota windows from the current project.
///
/// Parameters: tracker - files and log; automatic - leave accounts in use alone.
/// Returns: the exit status, or why the automatic check failed.
fn start_windows(tracker: &Tracker, automatic: bool) -> io::Result<u8> {
    eprintln!("tracker={:?} automatic={automatic}",tracker.root);
    let program = python_program().to_string_lossy().into_owned();
    if !automatic {
        let result = refresh::start(tracker, program);
        eprintln!("result=Ok({result})");
        return Ok(result);
    }
    let folder = std::env::current_dir()?;
    quota::check_once(tracker, program, refresh::git_root(&folder).unwrap_or(folder))?;
    eprintln!("result=Ok(0)");
    Ok(0)
}

/// Locate the Python tracker.
///
/// Parameters: none.
/// Returns: the program installed beside this one, or the one of the checkout.
pub fn python_program() -> PathBuf {
    let name = "codex-agent-tracker";
    let folder = std::env::current_exe().ok().and_then(|path| Some(path.parent()?.to_path_buf())).unwrap_or_default();
    let installed = folder.join(name);
    if installed.is_file() { installed } else { folder.join("../../scripts").join(name) }
}

/// Locate the speech engine.
///
/// Parameters: none; reads HOME and PATH.
/// Returns: the installed program, or None.
fn engine() -> Option<PathBuf> {
    let local = home_dir().join(".local/bin/agent-tts");
    if local.is_file() {
        return Some(local);
    }
    find_program("agent-tts")
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Only complete command lines are taken from the Python program.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn leaves_other_lines_to_python() {
        for line in ["", "queue", "queue cancel", "queue cancel -h", "queue list x", "reset --help", "status extra",
                     "start", "start --token t", "start --token t --label x --kind codex --pid bad",
                     "codex-select", "codex-select bad", "codex-select 2 extra", "w", "w 2 extra", "queue-worker extra",
                     "sessions list extra", "vibe-login extra", "process-pending-qwen-interrupts --delay=bad", "process-pending-qwen-interrupts --delay",
                     "set-child-pid --token a", "set-child-pid --token a --pid x", "speed 1 2", "silent maybe", "voice --text a"] {
            assert_eq!(Command::parse(&line.split_whitespace().collect::<Vec<_>>()), None, "{line}");
        }
        assert_eq!(Command::parse(&["status"]), Some(Command::Status));
        assert!(matches!(Command::parse(&["start", "--token", "t", "--label", "x", "--kind", "codex", "--pid", "7"]),
                         Some(Command::Start(_))));
        assert_eq!(Command::parse(&["codex-select", "2"]), Some(Command::CodexSelect { id: 2 }));
        assert_eq!(Command::parse(&["w", "2,4"]), Some(Command::WindowWait("2,4".into())));
        assert_eq!(Command::parse(&["queue-worker"]), Some(Command::QueueWorker));
        assert_eq!(Command::parse(&["sessions", "list", "--plain"]), Some(Command::SessionsList { plain: true }));
        assert_eq!(Command::parse(&["vibe-login"]), Some(Command::VibeLogin));
        assert_eq!(Command::parse(&["process-pending-qwen-interrupts", "--delay", "0.001"]),
                   Some(Command::ProcessPendingInterrupts { delay: 0.001 }));
        let child = Command::SetChildPid { token: "a".into(), pid: 7 };
        assert_eq!(Command::parse(&["set-child-pid", "--pid=7", "--token", "a"]), Some(child));
    }

    /// Decimal points are spoken, other periods stay.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn speaks_decimal_points() {
        assert_eq!(spoken_numbers("GPT 6.2 Sol. v1.0.3 .5"), "GPT 6 point 2 Sol. v1 point 0 point 3 .5");
    }
}
