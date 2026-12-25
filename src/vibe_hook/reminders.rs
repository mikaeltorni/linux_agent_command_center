//! Workflow plan instructions added to a Vibe conversation.

use super::{is_child, text, variable, vibe_path, Payload};
use crate::workflow::{self, checkpoint, progress};
use crate::{pyjson, pytext, state};
use serde_json::json;
use std::fs::{self, OpenOptions};
use std::io::{self, Read, Seek, Write};
use std::path::{Path, PathBuf};

const UNREADABLE_PLAN_NS: i64 = 30 * 1_000_000_000;

/// Give the startup instructions while the assigned plan is empty.
/// Parameters: payload - hook event.
/// Returns: the instructions, or None when they do not apply.
pub fn startup(payload: &Payload) -> Option<String> {
    let plan = PathBuf::from(variable("ACC_WORKFLOW_FILE"));
    if text(payload, "hook_event_name") != "pre_agent" || is_child(payload) || !plan.is_absolute() {
        return None;
    }
    match fs::metadata(&plan) {
        Ok(metadata) if metadata.len() == 0 => (),
        Err(error) if error.kind() == io::ErrorKind::NotFound => (),
        _ => return None,
    }
    selected_startup().map(|rules| format!("Use the assigned workflow path `{}`. {rules}", plan.display()))
}

/// Remind the main agent once about each overdue or unreadable plan revision.
/// Parameters: payload - hook event of a finished tool call.
/// Returns: the reminder, or None when it is not due.
pub fn checkpoint(payload: &Payload) -> Option<String> {
    let plan = PathBuf::from(variable("ACC_WORKFLOW_FILE"));
    let applies = text(payload, "hook_event_name") == "post_tool"
        && text(payload, "tool_status") == "success"
        && !is_child(payload)
        && plan.is_absolute()
        && plan.extension().is_some_and(|extension| extension == "md");
    if !applies {
        return None;
    }
    let signature = workflow::signature(&plan);
    let reminder = reminder(&plan)?;
    let revision = pyjson::dumps(&json!(signature), None, true);
    let claimed = claim(&plan, &revision, || workflow::signature(&plan) == signature);
    eprintln!("reminders::checkpoint claimed={claimed:?}");
    claimed.unwrap_or(false).then_some(reminder)
}

/// Compose the reminder that a plan needs.
/// Parameters: plan - assigned plan.
/// Returns: the reminder, or None for a plan in good order.
fn reminder(plan: &Path) -> Option<String> {
    let progress = progress::read(plan);
    let name = plan.display();
    if progress.checkpoint_due {
        return Some(format!("ACC reports an overdue workflow checkpoint for `{name}`."));
    }
    let unread = progress.awaiting_update
        && progress.tables.tasks.is_empty()
        && progress.state == "active"
        && progress.mode == "task";
    let requested = checkpoint::read_request(plan).filter(|_| unread)?.requested_at;
    if workflow::now_ns() - requested < UNREADABLE_PLAN_NS {
        return None;
    }
    selected_startup().map(|_| {
        format!(
            "ACC still cannot read Tasks and Microsteps in `{name}`. \
             Before the next project action, write or repair those tables and read them back. \
             Preserve existing evidence and mark the current action in_progress."
        )
    })
}

/// Claim the reminder for one plan revision, as tool calls can finish together.
/// Parameters: plan - assigned plan; revision - its identity; current - tells whether the plan is unchanged.
/// Returns: whether this call should remind, or the file error.
fn claim(plan: &Path, revision: &str, current: impl Fn() -> bool) -> io::Result<bool> {
    let path = plan.with_extension("checkpoint-reminder");
    let mut receipt = OpenOptions::new().read(true).append(true).create(true).open(path)?;
    receipt.lock()?;
    let mut seen = Vec::new();
    receipt.read_to_end(&mut seen)?;
    if seen == revision.as_bytes() || !current() {
        return Ok(false);
    }
    receipt.set_len(0)?;
    receipt.rewind()?;
    receipt.write_all(revision.as_bytes())?;
    Ok(true)
}

/// Read the workflow startup rules when the user selected that policy for Vibe.
/// Parameters: none; reads the environment.
/// Returns: the rules without their heading.
fn selected_startup() -> Option<String> {
    let home = match variable("VIBE_HOME") {
        home if home.is_empty() => state::home_dir().join(".vibe"),
        home => vibe_path(&home),
    };
    let instructions = fs::read_to_string(home.join("AGENTS.md")).ok()?;
    let (_, block) = instructions.split_once("<!-- programming-prompts:vibe-workflow-startup:start -->")?;
    let (body, _) = block.split_once("<!-- programming-prompts:vibe-workflow-startup:end -->")?;
    let rules = pytext::strip(body.split_once("\n\n")?.1);
    (!rules.is_empty()).then(|| rules.to_string())
}
