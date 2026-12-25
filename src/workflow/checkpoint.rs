//! Prompt and turn-end checkpoints beside a workflow plan.
use super::plan::{self, SIZE_LIMIT};
use super::{agent_plans, modified_ns, plan_path};
use crate::state::store;
use crate::{pyjson, pytext};
use serde_json::{json, Map, Value};
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::Path;

const CHECKPOINT_LIMIT: u64 = 4096;

/// Latest prompt recorded for a plan. Times are nanoseconds since the epoch.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Request {
    pub requested_at: i64,
    pub plan_requested_at: i64,
    pub mode: Option<String>,
    pub turn_id: Option<String>,
    pub retained_plan: Option<i64>,
    pub steering: bool,
    pub steering_receipt: i64,
    pub awaiting_input: bool,
    pub boot_continuation: i64,
}

/// End of the turn that a request started.
#[derive(Clone, Debug, PartialEq)]
pub struct Completion {
    pub requested_at: i64,
    pub completed_at: i64,
    pub outcome: String,
    pub shutdown_interrupted: bool,
}

/// A prompt to record. Unset fields mean an ordinary new task.
#[derive(Clone, Debug, Default)]
pub struct Prompt {
    pub submitted_at: f64,
    pub mode: String,
    pub turn_id: String,
    pub recovered_plan: Option<i64>,
    pub new_plan: bool,
    pub steering: bool,
    pub text: String,
    pub retain_plan: bool,
}

/// Read a small checkpoint file.
/// Parameters: path - JSON file.
/// Returns: its object, or None when missing, oversized or invalid.
fn read_object(path: &Path) -> Option<Map<String, Value>> {
    let small = fs::metadata(path).ok()?.len() <= CHECKPOINT_LIMIT;
    let bytes = small.then(|| fs::read(path).ok()).flatten()?;
    match serde_json::from_slice(&bytes) {
        Ok(Value::Object(object)) => Some(object),
        _ => None,
    }
}

/// Read the latest prompt checkpoint.
/// Parameters: plan - plan path.
/// Returns: the validated request, or None.
pub fn read_request(plan: &Path) -> Option<Request> {
    let document = read_object(&plan.with_extension("request.json"))?;
    let integer = |key: &str| document.get(key).and_then(Value::as_i64);
    let flag = |key: &str| document.get(key) == Some(&Value::Bool(true));
    let requested_at = integer("requested_at_ns").filter(|value| *value > 0)?;
    let within = |key: &str, default: i64| match document.get(key) {
        None => Some(default),
        Some(value) => value.as_i64().filter(|value| (0..=requested_at).contains(value)),
    };
    let plan_requested_at = within("plan_requested_at_ns", requested_at)?;
    let mode = document.get("mode").and_then(Value::as_str);
    Some(Request {
        requested_at,
        plan_requested_at,
        mode: mode.filter(|mode| matches!(*mode, "task" | "continue" | "question")).map(String::from),
        turn_id: document.get("turn_id").and_then(Value::as_str).map(String::from),
        retained_plan: within("retained_plan_requested_at_ns", plan_requested_at),
        steering: flag("steering"),
        steering_receipt: integer("steering_receipt_ns").unwrap_or(0).max(0),
        awaiting_input: flag("awaiting_input"),
        boot_continuation: integer("boot_continuation_ns").filter(|value| *value > requested_at).unwrap_or(0),
    })
}

/// Read the latest turn-end checkpoint.
/// Parameters: plan - plan path.
/// Returns: the validated completion, or None.
pub fn read_completion(plan: &Path) -> Option<Completion> {
    let document = read_object(&plan.with_extension("completion.json"))?;
    let requested_at = document.get("requested_at_ns")?.as_i64()?;
    let completed_at = document.get("completed_at_ns")?.as_i64()?;
    let outcome = document.get("outcome")?.as_str()?.to_string();
    let valid = 0 < requested_at && requested_at <= completed_at && is_outcome(&outcome);
    let shutdown_interrupted = document.get("shutdown_interrupted") == Some(&Value::Bool(true));
    valid.then_some(Completion { requested_at, completed_at, outcome, shutdown_interrupted })
}

/// Recognize a turn outcome.
/// Parameters: outcome - text to check.
/// Returns: true for Complete and Interrupted.
fn is_outcome(outcome: &str) -> bool {
    matches!(outcome, "Complete" | "Interrupted")
}

/// Convert epoch seconds the way Python's `int(seconds * 1e9)` does.
/// Parameters: seconds - epoch seconds.
/// Returns: truncated nanoseconds.
fn nanoseconds(seconds: f64) -> i64 {
    (seconds * 1_000_000_000.0) as i64
}

/// Replace a checkpoint while the request lock is held.
/// Parameters: path - checkpoint; document - new contents.
/// Returns: nothing, or a file error.
fn write(path: &Path, document: Value) -> io::Result<()> {
    store::replace(path, &path.with_extension("json.tmp"), &(pyjson::dumps(&document, None, true) + "\n"))
}

/// Record a prompt and prepare the plan for it.
/// Parameters: source - project directory or plan; prompt - accepted prompt.
/// Returns: whether a newer checkpoint was written, or a file error.
pub fn record_request(source: &Path, prompt: &Prompt) -> io::Result<bool> {
    let plan = plan_path(source);
    let requested_at = nanoseconds(prompt.submitted_at);
    if !plan.is_absolute() {
        return Ok(false);
    }
    let _lock = store::lock(&plan.with_extension("request.lock"))?;
    let stored = read_request(&plan);
    let is_first = stored.is_none();
    let previous = stored.unwrap_or_default();
    let mut mode = if prompt.mode.is_empty() { "task" } else { &prompt.mode };
    let (mut new_plan, mut steering) = (prompt.new_plan, prompt.steering);
    let mut turn_id = prompt.turn_id.as_str();
    if steering && turn_id.is_empty() {
        turn_id = previous.turn_id.as_deref().unwrap_or("");
    }
    let same_turn = !turn_id.is_empty() && previous.turn_id.as_deref() == Some(turn_id);
    let recovering = !same_turn && 0 < previous.boot_continuation && previous.boot_continuation <= requested_at;
    if recovering {
        (mode, new_plan, steering) = ("continue", false, false);
    }
    let migrated = prompt.recovered_plan.filter(|_| previous.mode.is_none());
    if same_turn && read_completion(&plan).is_some_and(|end| end.requested_at == previous.requested_at) {
        return Ok(false);
    }
    let repeated = !same_turn || (previous.mode.as_deref() == Some(mode) && previous.steering == steering);
    if requested_at < previous.requested_at || (requested_at == previous.requested_at && migrated.is_none() && repeated) {
        return Ok(false);
    }
    let retained = migrated.unwrap_or(if same_turn { previous.retained_plan.unwrap_or(0) } else { previous.plan_requested_at });
    let mut plan_requested = if matches!(mode, "continue" | "question") { retained } else { requested_at };
    let promptless = prompt.retain_plan && prompt.text.is_empty() && !is_first;
    if new_plan && !same_turn && !promptless {
        open_plan(&plan, requested_at, previous.steering_receipt)?;
        plan_requested = requested_at;
    } else if steering || same_turn || promptless {
        plan_requested = migrated.unwrap_or(previous.plan_requested_at);
    }
    let receipt = if steering { append_followup(&plan, &prompt.text, requested_at, previous.steering_receipt).unwrap_or(0) } else { 0 };
    let mut document = json!({
        "requested_at_ns": requested_at, "plan_requested_at_ns": plan_requested, "mode": mode, "turn_id": turn_id,
        "retained_plan_requested_at_ns": retained, "steering": steering, "steering_receipt_ns": receipt,
    });
    if (same_turn || steering) && previous.awaiting_input {
        document["awaiting_input"] = true.into();
    }
    if !recovering && previous.boot_continuation > requested_at {
        document["boot_continuation_ns"] = previous.boot_continuation.into();
    }
    write(&plan.with_extension("request.json"), document)?;
    eprintln!("checkpoint::record_request plan={} mode={mode}", plan.display());
    Ok(true)
}

/// Archive an older plan and reserve an empty one.
/// Parameters: plan - plan path; requested_at - prompt time; receipt - time of ACC's own last append.
/// Returns: nothing, or a file error.
fn open_plan(plan: &Path, requested_at: i64, receipt: i64) -> io::Result<()> {
    let modified = match fs::metadata(plan) {
        Ok(metadata) => Some(modified_ns(&metadata)),
        Err(error) if error.kind() == io::ErrorKind::NotFound => None,
        Err(error) => return Err(error),
    };
    if modified.is_some_and(|modified| modified < requested_at || modified == receipt) {
        let archive = plan.with_extension(format!("{requested_at}.previous.md"));
        fs::rename(plan, &archive)?;
        archive_agents(plan, &archive)?;
    }
    match File::options().write(true).create_new(true).mode(0o600).open(plan) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => Err(error),
        _ => Ok(()),
    }
}

/// Move finished subagent plans beside an archived parent.
/// Parameters: plan - old parent path; archive - new parent path.
/// Returns: nothing, or a file error. Plans with open steps stay, as their agents may still run.
fn archive_agents(plan: &Path, archive: &Path) -> io::Result<()> {
    let target = archive.with_extension("agents");
    for path in agent_plans(plan) {
        if plan::agent_steps(&path).iter().any(|step| plan::is_open(&step.status)) {
            continue;
        }
        if !target.is_dir() {
            DirBuilder::new().mode(0o700).create(&target)?;
        }
        fs::rename(&path, target.join(path.file_name().unwrap_or_default()))?;
    }
    Ok(())
}

/// Append a follow-up prompt to a plan the agent has not updated since.
/// Parameters: plan - plan path; prompt - prompt text; requested_at - prompt time; receipt - last append time.
/// Returns: the new modification time, 0 when nothing was appended, or a file error.
fn append_followup(plan: &Path, prompt: &str, requested_at: i64, receipt: i64) -> io::Result<i64> {
    let words: Vec<&str> = prompt.split(pytext::is_space).filter(|word| !word.is_empty()).collect();
    let text = words.join(" ");
    if text.is_empty() {
        return Ok(0);
    }
    let mut excerpt: String = text.chars().take(1000).collect();
    if excerpt.len() < text.len() {
        excerpt.push('…');
    }
    let excerpt = excerpt.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");
    let entry = format!("\n\n> Follow-up received: {excerpt}\n").into_bytes();
    let mut file = OpenOptions::new().read(true).append(true).custom_flags(libc::O_NOFOLLOW).open(plan)?;
    let metadata = file.metadata()?;
    let (size, modified) = (metadata.len(), modified_ns(&metadata));
    let updated = modified > requested_at && modified != receipt;
    if updated || size == 0 || size + entry.len() as u64 > SIZE_LIMIT {
        return Ok(0);
    }
    file.seek(SeekFrom::Start(size.saturating_sub(entry.len() as u64)))?;
    let mut tail = Vec::new();
    file.read_to_end(&mut tail)?;
    if tail != entry {
        file.write_all(&entry)?;
    }
    Ok(modified_ns(&file.metadata()?))
}

/// Record the end of the current turn.
/// Parameters: source - project directory or plan; completed_at - epoch seconds;
///     outcome - Complete or Interrupted; shutdown - whether a system shutdown ended it.
/// Returns: whether a newer end was written, or a file error.
pub fn record_completion(source: &Path, completed_at: f64, outcome: &str, shutdown: bool) -> io::Result<bool> {
    let plan = plan_path(source);
    let ended = nanoseconds(completed_at);
    if !plan.is_absolute() || !is_outcome(outcome) {
        return Ok(false);
    }
    let _lock = store::lock(&plan.with_extension("request.lock"))?;
    let Some(request) = read_request(&plan).filter(|request| ended >= request.requested_at) else { return Ok(false) };
    let interrupted = outcome == "Interrupted";
    if let Some(end) = read_completion(&plan).filter(|end| end.requested_at == request.requested_at) {
        let new_evidence = shutdown && interrupted && end.outcome == outcome && !end.shutdown_interrupted;
        if end.completed_at > ended || (end.completed_at == ended && !new_evidence) {
            return Ok(false);
        }
    }
    let mut document = json!({"requested_at_ns": request.requested_at, "completed_at_ns": ended, "outcome": outcome});
    if interrupted && shutdown {
        document["shutdown_interrupted"] = true.into();
    }
    write(&plan.with_extension("completion.json"), document)?;
    eprintln!("checkpoint::record_completion plan={} outcome={outcome}", plan.display());
    Ok(true)
}
