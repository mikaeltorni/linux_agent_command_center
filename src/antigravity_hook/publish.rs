//! The journal of a conversation and the turn events that follow from it.

use super::{conversation_id, dispatch, history, launch_status_path, Launch, Sample};
use crate::nvidia_proxy::translate::truthy;
use crate::workflow::{checkpoint, progress};
use crate::{atomic_file, clock, pyjson};
use serde_json::{json, Value};
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

/// `antigravity_status.py` recognizes continued turns by the same prefix.
const CONTINUATION_PREFIX: &str = "ag-resume-";
/// Longest prompt in characters, below the size limit of one argument.
const PROMPT_LIMIT: usize = 16_000;
const TAIL_BYTES: u64 = 8192;

/// Tell whether the agent works on a turn.
/// Parameters: state - native state.
/// Returns: true while it computes or runs a tool.
fn is_active(state: &Value) -> bool {
    state == "working" || state == "tool_use"
}

/// Tell whether the agent finished.
/// Parameters: state - native state.
/// Returns: true for a completed or failed turn.
fn is_finished(state: &Value) -> bool {
    state == "idle" || state == "error"
}

/// Add a sample to the journal and send the events it causes.
/// Parameters: launch - ACC run; sample - observed state.
/// Returns: nothing, or the first file error.
pub fn publish(launch: &Launch, mut sample: Sample) -> io::Result<()> {
    let directory = launch.root.join("antigravity");
    DirBuilder::new().recursive(true).mode(0o700).create(&directory)?;
    let path = directory.join(format!("{}.jsonl", sample.conversation));
    let mut journal = OpenOptions::new().read(true).append(true).create(true).mode(0o600).open(&path)?;
    journal.lock()?;
    let (last, torn) = last_row(&mut journal)?;
    let same_launch = last["launch"] == launch.token.as_str();
    let own = if same_launch { last.clone() } else { Value::Null };
    if sample.total.is_null() {
        sample.total = last["total"].clone();
    }
    if launch.hooks_enabled && !launch.hook {
        // The status line may only add or clear a review of the turn that the hooks opened.
        let review = sample.state == "reviewing" && truthy(&own["turn"]);
        let reviewed = own["state"] == "reviewing" && is_active(&sample.state);
        if !review && !reviewed {
            sample.state = own["state"].clone();
        }
    }
    let mut turn = own["turn"].as_str().unwrap_or_default().to_string();
    let owns_turn = launch.hook || !launch.hooks_enabled;
    let starting = owns_turn && (is_active(&sample.state) || sample.state == "reviewing") && turn.is_empty();
    let stopping = owns_turn && is_finished(&sample.state) && !turn.is_empty();
    let since = if last.is_null() {
        // A new conversation in this window has no journal of its own yet.
        finished_at(&launch.root, &launch.token)
    } else if turn.is_empty() {
        last["idle_since"].as_f64().or(last["at"].as_f64())
    } else {
        last["at"].as_f64()
    };

    // During a turn, even an unchanged status can bring new prompts in the history.
    let mut prompts = Vec::new();
    let mut offset = None;
    if let Some(since) = since.filter(|_| starting || !turn.is_empty()) {
        let start = last["history_offset"].as_u64().unwrap_or(0);
        let (found, end) = history::submitted(&sample.conversation, since, sample.at, start);
        prompts = found;
        offset = Some(end);
    }
    let unchanged = last["state"] == sample.state && last["total"] == sample.total && last["cwd"] == sample.cwd;
    if prompts.is_empty() && same_launch && unchanged {
        return Ok(());
    }

    let mut started = own["started_at"].as_f64();
    if starting {
        let continued = if prompts.is_empty() { continued_since(&own) } else { None };
        let id = random_id()?;
        turn = if continued.is_some() { format!("{CONTINUATION_PREFIX}{id}") } else { id };
        started = Some(continued.unwrap_or(sample.at));
    }
    let events = events(&prompts, starting, stopping.then(|| sample.state == "error"));
    let mut row = json!({"at": sample.at, "state": sample.state, "total": sample.total, "cwd": sample.cwd, "launch": launch.token});
    if let Some(offset) = offset {
        row["history_offset"] = offset.into();
    }
    let open = !turn.is_empty() && !stopping;
    row["turn"] = if open { turn.as_str().into() } else { "".into() };
    row["started_at"] = if open { json!(started.unwrap_or(sample.at)) } else { Value::Null };
    if !open {
        if same_launch && sample.state == "idle" {
            row["idle_run_start"] = started.map_or_else(|| own["idle_run_start"].clone(), Into::into);
            row["idle_turn"] = if turn.is_empty() { own["idle_turn"].clone() } else { turn.as_str().into() };
        }
        // Refreshes between a prompt and its first event must not move this
        // boundary past the prompt's history entry.
        row["idle_since"] = json!(since.filter(|_| !stopping).unwrap_or(sample.at));
    }
    journal.write_all(format!("{}{row}\n", if torn { "\n" } else { "" }).as_bytes())?;
    write_launch_status(launch, &sample.conversation, &row)?;
    eprintln!("publish starting={starting} stopping={stopping} prompts={}", prompts.len());
    if events.is_empty() {
        return Ok(());
    }
    dispatch::send(launch, &path.with_extension("dispatch"), &events, &turn, journal)
}

/// List the tracker commands for one change.
/// Parameters: prompts - new prompts; starting - a turn begins; stopped - whether an ending turn failed.
/// Returns: the arguments of each command. The tracker treats more starts of one turn as steering.
fn events(prompts: &[String], starting: bool, stopped: Option<bool>) -> Vec<Vec<String>> {
    let short = |text: &String| text.chars().take(PROMPT_LIMIT).collect::<String>();
    let mut events: Vec<Vec<String>> =
        prompts.iter().map(|text| vec!["turn-start".into(), format!("--prompt={}", short(text))]).collect();
    if starting && prompts.is_empty() {
        events.push(vec!["turn-start".into()]);
    }
    if let Some(failed) = stopped {
        events.push(vec!["turn-complete".into(), "--status".into(), u8::from(failed).to_string()]);
    }
    events
}

/// Read the newest journal row.
/// Parameters: journal - open journal.
/// Returns: the row, null for none, and whether an interrupted write left the last line unfinished.
fn last_row(journal: &mut File) -> io::Result<(Value, bool)> {
    let size = journal.metadata()?.len();
    let mut start = size.saturating_sub(TAIL_BYTES);
    loop {
        journal.seek(SeekFrom::Start(start))?;
        let mut tail = Vec::new();
        journal.read_to_end(&mut tail)?;
        let torn = tail.last().is_some_and(|byte| *byte != b'\n');
        let row = tail
            .split(|byte| *byte == b'\n')
            .rev()
            .filter_map(|line| serde_json::from_slice::<Value>(line).ok())
            .find(Value::is_object);
        match row {
            Some(row) => return Ok((row, torn)),
            None if start == 0 => return Ok((Value::Null, torn)),
            None => start = start.saturating_sub(TAIL_BYTES * 16),
        }
    }
}

/// Find the start of the run that an automatic invocation continues.
/// Parameters: own - last journal row of this run.
/// Returns: the original start when the plan still has work of the same turn.
fn continued_since(own: &Value) -> Option<f64> {
    let prior = own["idle_run_start"].as_f64().filter(|start| *start != 0.0)?;
    let plan = PathBuf::from(std::env::var("ACC_WORKFLOW_FILE").ok()?);
    if !plan.is_absolute() {
        return None;
    }
    let request = checkpoint::read_request(&plan).unwrap_or_default();
    let same_turn = request.turn_id.as_deref() == own["idle_turn"].as_str();
    let working = same_turn && progress::read(&plan).tables.tasks.iter().any(|task| task.status == "in_progress");
    working.then_some(prior)
}

/// Read the current state of a run.
/// Parameters: root - tracker state directory; token - run token.
/// Returns: the state object, null when missing or invalid.
pub fn launch_status(root: &Path, token: &str) -> Value {
    fs::read(launch_status_path(root, token))
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .filter(|row: &Value| row["state"].is_string())
        .unwrap_or_default()
}

/// Find when the last turn of a run ended.
/// Parameters: root - tracker state directory; token - run token.
/// Returns: epoch seconds, or None while a turn is open or before the first.
fn finished_at(root: &Path, token: &str) -> Option<f64> {
    let status = launch_status(root, token);
    if !is_finished(&status["state"]) {
        return None;
    }
    let conversation = conversation_id(status["conversation"].as_str()?)?;
    let journal = File::open(root.join("antigravity").join(format!("{conversation}.jsonl"))).ok()?;
    let mut finished = None;
    let mut open = false;
    for line in BufReader::new(journal).split(b'\n') {
        let row: Value = serde_json::from_slice(&line.ok()?).unwrap_or_default();
        let own = row["launch"] == token;
        if own && truthy(&row["turn"]) {
            finished = None;
        } else if own && open && is_finished(&row["state"]) {
            finished = row["at"].as_f64();
        }
        open = own && truthy(&row["turn"]);
    }
    finished
}

/// Replace the file that ACC reads for the current state of a run.
/// Parameters: launch - ACC run; conversation - native ID; row - new journal row.
/// Returns: nothing, or the file error.
fn write_launch_status(launch: &Launch, conversation: &str, row: &Value) -> io::Result<()> {
    let started = row["started_at"].as_f64().map_or(String::new(), clock::iso_time);
    let status = json!({"conversation": conversation, "state": row["state"], "started_at": started});
    atomic_file::write(&launch_status_path(&launch.root, &launch.token), &pyjson::dumps(&status, None, true), 0o600)
}

/// Create a turn ID.
/// Parameters: none.
/// Returns: 32 random hexadecimal digits.
fn random_id() -> io::Result<String> {
    Ok(fs::read_to_string("/proc/sys/kernel/random/uuid")?.trim().replace('-', ""))
}
