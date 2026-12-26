//! Keep Phrase Automation notes in step with agent sessions through its `pa` command.

use crate::pytext;
use serde::Deserialize;
use serde_json::{json, Value};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::{env, fs};

/// One change to a note, or a question about the command.
#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Tell which command would run; empty when Phrase Automation is missing.
    Command,
    /// Finish the note when the message is exactly "commit".
    Commit { message: String, note: String, notes_file: String },
    /// Hand the note to another agent. An empty harness only marks the transfer.
    Transfer { note: String, notes_file: String, harness: String, model: String, effort: String, instance: i64, worktree: String },
    /// Add a note for a new prompt.
    Add { text: String, harness: String, project: String, model: String, effort: String },
}

/// Run one operation.
///
/// Parameters: operation - decoded request.
/// Returns: its `value`, and a `log` line for the tracker log unless nothing happened.
pub fn run(operation: &Operation) -> Value {
    match operation {
        Operation::Command => json!({"value": installed().unwrap_or_default()}),
        Operation::Commit { message, note, notes_file } => {
            if pytext::strip(message) != "commit" || pytext::strip(note).is_empty() {
                return json!({"value": false});
            }
            change("mark-done", "mark-in-progress-done", [note, notes_file], &[], "")
        }
        Operation::Transfer { note, notes_file, harness, model, effort, instance, worktree } => {
            let harness = pytext::strip(harness);
            let instance = instance.to_string();
            let receiver = [
                "--harness", harness,
                "--model", pytext::strip(model),
                "--effort", pytext::strip(effort),
                "--codex-instance", &instance,
                "--worktree", pytext::strip(worktree),
            ];
            let (options, shown) = if harness.is_empty() { (&[][..], "(unchanged)") } else { (&receiver[..], harness) };
            change("mark-transferred", "mark-in-progress-transferred", [note, notes_file], options, &format!(" receiver={shown}"))
        }
        Operation::Add { text, harness, project, model, effort } => {
            let options = [("--harness", harness), ("--project-path", project), ("--model", model), ("--effort", effort)];
            match add(pytext::strip(text), &options) {
                Ok(link) => json!({
                    "value": link,
                    "log": format!("phrase_automation add-in-progress ok note_id={} notes_file={}", link[0], link[1]),
                }),
                Err(reason) => json!({"value": ["", ""], "log": format!("phrase_automation add-in-progress {reason}")}),
            }
        }
    }
}

/// Find a program on `PATH`.
///
/// Parameters: name - program name.
/// Returns: its path, or None.
fn on_path(name: &str) -> Option<PathBuf> {
    let runs = |path: &PathBuf| fs::metadata(path).is_ok_and(|data| data.is_file() && data.permissions().mode() & 0o111 != 0);
    env::split_paths(&env::var_os("PATH")?).map(|folder| folder.join(name)).find(runs)
}

/// Find Phrase Automation, installed or as the configured source folder.
///
/// Parameters: none.
/// Returns: the start of its command line, or None.
fn installed() -> Option<Vec<String>> {
    if let Some(path) = on_path("pa") {
        return Some(vec![path.to_string_lossy().into_owned()]);
    }
    let folder = env::var("KBW_PROJECT_DIR").ok()?;
    let folder = pytext::strip(&folder);
    let main = Path::new(folder).join("main.py");
    (!folder.is_empty() && main.is_file()).then(|| vec!["python3".into(), main.to_string_lossy().into_owned()])
}

/// Run Phrase Automation.
///
/// Parameters: arguments - its arguments.
/// Returns: its output, or why it failed as `(started, reason)`.
fn call(arguments: &[&str]) -> Result<String, (bool, String)> {
    let command = installed().unwrap_or_else(|| vec!["pa".into()]);
    let output = Command::new(&command[0])
        .args(&command[1..])
        .args(arguments)
        .output()
        .map_err(|error| (false, format!("error={error}")))?;
    if output.status.success() {
        return Ok(String::from_utf8_lossy(&output.stdout).into_owned());
    }
    let status = output.status.code().map_or_else(|| output.status.to_string(), |code| code.to_string());
    let errors = String::from_utf8_lossy(&output.stderr);
    Err((true, format!("status={status} stderr={}", pytext::strip(&errors))))
}

/// Change a linked note.
///
/// Parameters: label - name for the log; command - Phrase Automation command; link - note ID and
/// notes file; options - further arguments; detail - extra text for the success line.
/// Returns: whether it worked, with the log line.
fn change(label: &str, command: &str, link: [&str; 2], options: &[&str], detail: &str) -> Value {
    let [note, notes_file] = link.map(pytext::strip);
    let label = format!("phrase_automation {label}");
    if note.is_empty() || notes_file.is_empty() {
        return json!({"value": false, "log": format!("{label} skipped note_id={note:?} notes_file={notes_file:?}")});
    }
    let mut arguments = vec![command, "--id", note, "--notes-file", notes_file];
    arguments.extend(options);
    match call(&arguments) {
        Ok(_) => json!({"value": true, "log": format!("{label} ok note_id={note}{detail}")}),
        Err((started, reason)) => {
            let failed = if started { "command failed" } else { "failed" };
            json!({"value": false, "log": format!("{label} {failed} note_id={note} {reason}")})
        }
    }
}

/// Add a note for a prompt.
///
/// Parameters: text - trimmed prompt; options - option names and values, where empty values are left out.
/// Returns: the note ID and notes file, or the reason for the log.
fn add(text: &str, options: &[(&str, &String)]) -> Result<[String; 2], String> {
    if text.is_empty() {
        return Err("skipped: blank prompt".into());
    }
    let mut arguments = vec!["add-in-progress", "--text", text];
    for (name, value) in options.iter().filter(|(_, value)| !value.is_empty()) {
        arguments.extend([*name, value.as_str()]);
    }
    let output = call(&arguments).map_err(|(started, reason)| {
        format!("{} {reason}", if started { "command failed" } else { "failed" })
    })?;
    link(&output).ok_or_else(|| "returned invalid linkage".into())
}

/// Read the note link from the reply.
///
/// Parameters: output - printed text; diagnostics may come before a final JSON line.
/// Returns: the note ID and notes file, or None unless both are present.
fn link(output: &str) -> Option<[String; 2]> {
    let text = pytext::strip(output);
    // Only the last line may be the reply: an earlier object could belong to another note.
    let reply: Value = serde_json::from_str(text)
        .or_else(|_| serde_json::from_str(pytext::split_lines(text).last().copied().unwrap_or("")))
        .ok()?;
    let field = |name: &str| {
        let value = pytext::strip(reply.get(name)?.as_str()?);
        (!value.is_empty()).then(|| value.to_owned())
    };
    Some([field("note_id")?, field("notes_file")?])
}
