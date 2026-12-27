//! Shared launch decisions for clipboard, preview and live worktree transfers.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

#[derive(Deserialize)]
#[serde(tag = "step", rename_all = "snake_case")]
pub enum Request {
    History {
        instructions: String,
        compact: bool,
        available: bool,
        summary: String,
    },
    Launcher {
        harness: String,
        catalog: BTreeMap<String, String>,
    },
    Prompt(Prompt),
}

#[derive(Deserialize)]
pub struct Prompt {
    path: String,
    template: String,
    rules: Vec<String>,
    header: String,
    instructions: String,
    fallback: String,
    transcript: String,
    compact: bool,
    note: String,
    closure: String,
}

/// Route a parsed planning request.
/// Parameters: request - history facts, launcher catalog or prompt fields.
/// Returns: launch decision, launcher pair or composed instructions.
pub(super) fn answer(request: Request) -> Value {
    eprintln!("request=<redacted plan>");
    let result = match request {
        Request::History {
            instructions,
            compact,
            available,
            summary,
        } => history(&instructions, compact, available, &summary),
        Request::Launcher { harness, catalog } => launcher(&harness, catalog),
        Request::Prompt(fields) => prompt(fields),
    };
    eprintln!("result=<redacted plan>");
    result
}

/// Require usable history when a user supplies no additional instructions.
/// Parameters: instructions - free text; compact - require a summary; available - history exists; summary - generated summary.
/// Returns: refusal reason or the empty string.
fn refusal(instructions: &str, compact: bool, available: bool, summary: &str) -> &'static str {
    eprintln!("instructions=<redacted> compact={compact} available={available} summary=<redacted>");
    let reason = if !strip(instructions).is_empty() {
        ""
    } else if compact && strip(summary).is_empty() {
        "compact_unavailable_without_prompt"
    } else if !compact && !available {
        "empty_prompt_without_transcript"
    } else {
        ""
    };
    eprintln!("{reason:?}");
    reason
}

/// Decide whether to launch and which history body to package.
/// Parameters: instructions - user input; compact - requested mode; available - transcript present; summary - compactor output.
/// Returns: approval, refusal reason and compact file flag.
fn history(instructions: &str, compact: bool, available: bool, summary: &str) -> Value {
    eprintln!("instructions=<redacted> compact={compact} available={available} summary=<redacted>");
    let reason = refusal(instructions, compact, available, summary);
    let result = json!([reason.is_empty(), reason, compact && !summary.is_empty()]);
    eprintln!("{result}");
    result
}

/// Resolve the launcher spelling and its runtime using the shared CLI catalog.
/// Parameters: harness - requested command; catalog - available command names and runtimes.
/// Returns: trimmed launcher and resolved runtime name.
fn launcher(harness: &str, catalog: BTreeMap<String, String>) -> Value {
    eprintln!("harness={harness} catalog={catalog:?}");
    let name = match strip(harness) {
        "" => "ca",
        name => name,
    };
    let key = name.to_lowercase();
    let result = json!([name, catalog.get(&key).unwrap_or(&key)]);
    eprintln!("{result}");
    result
}

/// Assemble the handoff using the caller's public instruction templates.
/// Parameters: fields - target, instructions, optional history and note, and closure authorization.
/// Returns: the complete prompt.
fn prompt(fields: Prompt) -> Value {
    eprintln!("fields=<redacted prompt>");
    let mut parts = vec![fields.template.replace("{path}", strip(&fields.path))];
    parts.extend(fields.rules);
    let instructions = strip(&fields.instructions);
    parts.push(if instructions.is_empty() {
        fields.fallback
    } else {
        format!("{}\n{instructions}", fields.header)
    });
    if !fields.transcript.is_empty() {
        let label = if fields.compact {
            "Compacted chat-history instructions file"
        } else {
            "Chat transcript file"
        };
        parts.push(format!("{label}: {}", fields.transcript));
    }
    let note = strip(&fields.note);
    if !note.is_empty() {
        parts.push(format!("Original task note: {note}"));
    }
    if !fields.closure.is_empty() {
        parts.push(fields.closure);
    }
    eprintln!("result=<redacted prompt>");
    Value::String(parts.join("\n\n"))
}
