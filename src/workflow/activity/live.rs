//! Decide how a rollout row changes the open turn before invoking desktop callbacks.
use super::{continuation, goal, prompt, truthy, LazyLock, Regex};
use serde::Deserialize;
use serde_json::{json, Value};

pub(crate) static NATIVE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl$").unwrap());

#[derive(Deserialize)]
pub struct Input {
    item: Value,
    context: Value,
    filename: String,
    epoch: Option<i64>,
}

/// Determine the initial interaction for both replayed and live starts.
/// Parameters: payload - start data; new_goal - whether this turn opens a new goal.
/// Returns: continuation flag and interaction label.
pub(super) fn initial(payload: &Value, new_goal: bool) -> (bool, &'static str) {
    eprintln!("payload=<start> new_goal={new_goal}");
    let resume = continuation(payload) && !new_goal;
    let result = (resume, if resume { "continue" } else { "task" });
    eprintln!("result={result:?}");
    result
}

/// Describe the result of a terminal event.
/// Parameters: kind - native event name.
/// Returns: workflow outcome.
pub(super) fn outcome(kind: &str) -> &'static str {
    eprintln!("kind={kind}");
    let result = if kind == "turn_aborted" {
        "Interrupted"
    } else {
        "Complete"
    };
    eprintln!("result={result}");
    result
}

/// Keep the prior field when the new event omits a usable value.
/// Parameters: payload - event fields; context - prior fields; key - selected field.
/// Returns: event value, prior value or empty text.
fn retained(payload: &Value, context: &Value, key: &str) -> Value {
    eprintln!("payload=<event> context=<turn> key={key}");
    let result = if truthy(&payload[key]) {
        payload[key].clone()
    } else {
        context.get(key).cloned().unwrap_or(json!(""))
    };
    eprintln!("result=<turn field>");
    result
}

/// Reject late or repeated completions before writing any turn fields.
/// Parameters: context - current turn; id - incoming turn identifier.
/// Returns: callback to invoke for this event.
fn completion(context: &Value, id: &Value) -> &'static str {
    eprintln!("context=<turn> id=<turn id>");
    let result = if truthy(id) && truthy(&context["turn_id"]) && id != &context["turn_id"] {
        "stale"
    } else if truthy(id) && id == &context["last_completed_turn_id"] {
        "ignore"
    } else {
        "finish"
    };
    eprintln!("result={result}");
    result
}

/// Resolve identity and announcement readiness before the launcher lookup.
/// Parameters: input - event and prior context; turn - effective turn identifier.
/// Returns: start patch, binding candidate and announcement conditions.
fn start(input: &Input, turn: Value) -> Value {
    eprintln!("input=<event> turn=<turn id>");
    let c = &input.context;
    let (resume, mode) = initial(&input.item["payload"], truthy(&c["workflow_new_goal"]));
    let native = NATIVE
        .captures(&input.filename)
        .map(|cap| cap[1].to_owned());
    let result = json!({"action":"start","patch":{
        "turn_id":turn,"task_started_at":input.item.get("timestamp").cloned().unwrap_or(json!("")),
        "workflow_continuation":resume,"workflow_mode":mode},
        "identified":native.is_some() || truthy(&c["session_id"]),
        "bind":native.filter(|id|c["session_id"]==id.as_str()),
        "ready":truthy(&c["cwd"]) && c["turn_context_turn_id"]==turn});
    eprintln!("result=<start>");
    result
}

/// Select the state patch and external callback for a decoded row.
/// Parameters: input - timestamped event and current turn metadata.
/// Returns: callback description with optional context changes.
fn transition(input: &Input) -> Value {
    eprintln!("input=<event>");
    let item = &input.item;
    let p = &item["payload"];
    let c = &input.context;
    let turn = retained(p, c, "turn_id");
    let cwd = retained(p, c, "cwd");
    let timestamp = item.get("timestamp").cloned().unwrap_or(json!(""));
    let kind = p["type"].as_str().unwrap_or_default();
    let result = match item["type"].as_str() {
        Some("session_meta") => {
            json!({"action":"patch","patch":{"session_id":if truthy(&p["id"]){p["id"].clone()}else{json!("")},"cwd":cwd}})
        }
        Some("turn_context") => {
            json!({"action":"context","patch":{"cwd":cwd,"turn_id":turn,"turn_context_turn_id":turn},"refresh":truthy(&cwd)&&cwd!=c["cwd"]})
        }
        _ => match kind {
            "task_started" => start(input, turn),
            "task_complete" | "turn_aborted" => match completion(c, &p["turn_id"]) {
                "finish" => {
                    json!({"action":"finish","patch":{"last_completed_turn_id":turn,"task_completed_at":timestamp,"workflow_outcome":outcome(kind)}})
                }
                action => json!({"action":action}),
            },
            "thread_goal_updated" => {
                json!({"action":"goal","objective":input.epoch.map(|at|goal(item,at))})
            }
            "token_count" => {
                let info = &p["info"];
                let empty = json!({});
                json!({"action":"usage","usage":{
                    "total_token_usage":info.get("total_token_usage").unwrap_or(&empty),
                    "last_token_usage":info.get("last_token_usage").unwrap_or(&empty),
                    "model_context_window":info["model_context_window"],
                    "rate_limits":p.get("rate_limits").unwrap_or(&empty)}})
            }
            "user_message"
                if !truthy(&timestamp) || timestamp != c["last_user_message_timestamp"] =>
            {
                json!({"action":"message","patch":{"last_user_message_timestamp":timestamp}})
            }
            _ => json!({"action":"ignore"}),
        },
    };
    eprintln!("result=<transition>");
    result
}

/// Attribute user input independently of duplicate title events.
/// Parameters: input - decoded rollout and prior context.
/// Returns: transition with optional prompt and closed-turn flag.
pub fn decide(input: Input) -> Value {
    eprintln!("input=<event>");
    let turn = &input.context["turn_id"];
    let closed = truthy(turn) && turn == &input.context["last_completed_turn_id"];
    let mut result = transition(&input);
    if input.epoch.is_some() && !(closed && input.item["type"] == "response_item") {
        result["prompt"] = prompt(&input.item, turn.as_str().unwrap_or_default());
        result["closed"] = json!(closed);
    }
    eprintln!("result=<transition>");
    result
}
