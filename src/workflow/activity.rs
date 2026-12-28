//! Interpret native workflow activity without retaining private messages.
mod history;
pub(crate) mod live;
use crate::pytext::{strip, truthy};
use regex::Regex;
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::LazyLock;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    CompactPlan { phases: Vec<Vec<String>>, actions: Vec<Vec<String>> },
    Live { input: live::Input },
    Recover { path: std::path::PathBuf },
    Mode { prompt: String },
    Prompt { item: Value, started_turn: String },
    Continuation { payload: Value },
    Goal { item: Value, epoch: i64 },
    Event { item: Value },
    Interaction { mode: String, state: String },
}

static RESUME: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^/?(?:cont(?:inue)?|resume)(?:[.!\s\x1c-\x1f]|$)").unwrap());
static REQUEST: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?:^|[.!?,;]\s+|\band\s+)(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:fix|implement|add|change|update|create|remove|build|make changes)\b").unwrap()
});
static QUESTION: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(?:what|why|how|where|when|which|explain|status\b)").unwrap());

/// Distinguish continuation, question and task requests.
/// Parameters: prompt - user input.
/// Returns: interaction mode.
fn mode(prompt: &str) -> &'static str {
    eprintln!("prompt=<redacted>");
    let text = strip(prompt).to_lowercase();
    let result = if RESUME.is_match(&text) {
        "continue"
    } else if !REQUEST.is_match(&text) && (text.ends_with('?') || QUESTION.is_match(&text)) {
        "question"
    } else {
        "task"
    };
    eprintln!("result={result}");
    result
}

/// Read a genuine user message and its turn attribution.
/// Parameters: item - decoded rollout row.
/// Returns: text, image presence and turn ID for user events.
fn message(item: &Value) -> Option<(String, bool, &Value)> {
    eprintln!("item=<redacted event>");
    let p = &item["payload"];
    let result = match (item["type"].as_str(), p["type"].as_str()) {
        (Some("event_msg"), Some("user_message")) => {
            let text = p.get("message").map_or(Some(""), Value::as_str)?;
            Some((
                text.into(),
                truthy(&p["images"]) || truthy(&p["local_images"]),
                &p["turn_id"],
            ))
        }
        (Some("response_item"), Some("message")) if p["role"] == "user" => {
            let meta = &p["internal_chat_message_metadata_passthrough"];
            let parts = p["content"]
                .as_array()
                .map(Vec::as_slice)
                .unwrap_or_default();
            let text = parts
                .iter()
                .filter_map(|c| c["text"].as_str())
                .collect::<Vec<_>>()
                .join(" ");
            let image = parts.iter().any(|c| c["type"] == "input_image");
            let turn = if meta.is_object() {
                &meta["turn_id"]
            } else {
                &p["turn_id"]
            };
            let generated = meta["content_item_metadata"]
                .as_array()
                .is_some_and(|items| {
                    !items.is_empty() && !items.iter().any(|c| c["provenance"]["type"] == "user")
                });
            (!generated).then_some((text, image, turn))
        }
        _ => None,
    };
    eprintln!("result=<redacted message>");
    result
}

/// Exclude injected instructions and messages belonging to another turn.
/// Parameters: item - decoded rollout record; started_turn - current native turn identifier.
/// Returns: activity and display text or null.
fn prompt(item: &Value, started_turn: &str) -> Value {
    eprintln!("item=<redacted event> started_turn={started_turn}");
    let result = message(item)
        .and_then(|(text, image, turn)| {
            let text = strip(&text);
            let matches = started_turn.is_empty() || !truthy(turn) || turn == started_turn;
            let injected = [
                "# AGENTS.md",
                "<environment_context>",
                "<codex_internal_context",
            ]
            .iter()
            .any(|prefix| text.starts_with(prefix));
            (matches && !injected && (image || !text.is_empty())).then(|| {
                json!([
                    mode(text),
                    if text.is_empty() {
                        "[Image attachment]"
                    } else {
                        text
                    }
                ])
            })
        })
        .unwrap_or(Value::Null);
    eprintln!("result=<redacted activity>");
    result
}

/// Recognize explicit goal-triggered starts.
/// Parameters: payload - decoded lifecycle data.
/// Returns: whether a goal initiated the turn.
fn continuation(payload: &Value) -> bool {
    eprintln!("payload=<redacted event>");
    let result =
        payload["type"] == "task_started" && payload["turn_attribution"]["turn_trigger"] == "goal";
    eprintln!("result={result}");
    result
}

/// Accept a newly created goal before it has consumed time or tokens.
/// Parameters: item - timestamped rollout event; epoch - creation second from the event timestamp.
/// Returns: goal objective or null.
fn goal(item: &Value, epoch: i64) -> Value {
    eprintln!("item=<redacted event> epoch={epoch}");
    let p = &item["payload"];
    let goal = &p["goal"];
    let equal = |v: &Value, n: i64| {
        v.as_i64() == Some(n)
            || v.as_f64() == Some(n as f64)
            || v.as_bool().is_some_and(|b| i64::from(b) == n)
    };
    let valid = item["type"] == "event_msg"
        && p["type"] == "thread_goal_updated"
        && goal["status"] == "active"
        && goal["objective"]
            .as_str()
            .is_some_and(|s| !strip(s).is_empty())
        && equal(&goal["tokensUsed"], 0)
        && equal(&goal["timeUsedSeconds"], 0)
        && goal["createdAt"].as_i64() == Some(epoch)
        && equal(&goal["updatedAt"], epoch);
    let result = if valid {
        goal["objective"].clone()
    } else {
        Value::Null
    };
    eprintln!("result=<redacted objective>");
    result
}

/// Validate lifecycle transitions and retain native attribution.
/// Parameters: item - decoded rollout event.
/// Returns: event name, turn ID and continuation flag or null.
fn event(item: &Value) -> Value {
    eprintln!("item=<redacted event>");
    let p = &item["payload"];
    let valid = item["type"] == "event_msg"
        && matches!(
            p["type"].as_str(),
            Some("task_started" | "task_complete" | "turn_aborted")
        )
        && p["turn_id"].as_str().is_some_and(|s| !s.is_empty());
    let result = if valid {
        json!([p["type"], p["turn_id"], continuation(p)])
    } else {
        Value::Null
    };
    eprintln!("result={result}");
    result
}

/// Name the conversational activity independently of measured task work.
/// Parameters: mode - interaction type; state - progress status.
/// Returns: labeled interaction or empty object.
fn interaction(mode: &str, state: &str) -> Value {
    eprintln!("mode={mode} state={state}");
    let label = match mode {
        "question" if state == "complete" => "Question answered",
        "question" => "Question",
        "continue" => "Continuing",
        "steering" => "Updating plan",
        _ => "Task",
    };
    let result = if mode.is_empty() {
        json!({})
    } else {
        json!({"mode":mode,"state":state,"label":label})
    };
    eprintln!("result={result}");
    result
}

/// Route a typed activity request.
/// Parameters: operation - selected classification with its inputs.
/// Returns: native API response.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<redacted workflow>");
    let result = match operation {
        Operation::CompactPlan { phases, actions } => {
            let tables = super::plan::compact(&phases, &actions);
            let tasks: Vec<_> = tables.tasks.iter().map(|t| (&t.name, &t.status)).collect();
            let steps: Vec<_> = tables.steps.iter()
                .map(|s| (s.number, &s.phase, &s.action, &s.status, &s.evidence)).collect();
            json!([tasks, steps])
        }
        Operation::Live { input } => live::decide(input),
        Operation::Recover { path } => history::recover(&path),
        Operation::Mode { prompt } => json!(mode(&prompt)),
        Operation::Prompt { item, started_turn } => prompt(&item, &started_turn),
        Operation::Goal { item, epoch } => goal(&item, epoch),
        Operation::Event { item } => event(&item),
        Operation::Continuation { payload } => json!(continuation(&payload)),
        Operation::Interaction { mode, state } => interaction(&mode, &state),
    };
    eprintln!("result=<redacted activity>");
    json!({"result":result,"events":[]})
}
