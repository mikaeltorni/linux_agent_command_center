//! Translate a Responses request into a Chat Completions request.

use crate::pyjson;
use serde_json::{json, Map, Value};

/// Tell whether Python would treat a JSON value as true.
/// Parameters: value - JSON value.
/// Returns: false for null, false, zero and empty text or containers.
pub fn truthy(value: &Value) -> bool {
    match value {
        Value::Null => false,
        Value::Bool(flag) => *flag,
        Value::Number(number) => number.as_f64() != Some(0.0),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(map) => !map.is_empty(),
    }
}

/// Join the text parts of a message; images and other parts are ignored.
/// Parameters: content - a string or a list of typed parts.
/// Returns: the plain text.
fn content_text(content: Option<&Value>) -> String {
    match content {
        Some(Value::String(text)) => text.clone(),
        Some(Value::Array(parts)) => parts
            .iter()
            .filter_map(|part| match part["type"].as_str() {
                Some("input_text" | "output_text" | "text") => part["text"].as_str(),
                _ => part.as_str(),
            })
            .collect(),
        _ => String::new(),
    }
}

/// Pick the identifier that links a tool call to its output.
/// Parameters: item - a function_call or function_call_output item.
/// Returns: call_id, else id, else an empty string.
fn call_id(item: &Value) -> Value {
    ["call_id", "id"].iter().map(|key| &item[*key]).find(|id| truthy(id)).cloned().unwrap_or_else(|| json!(""))
}

/// Translate one input item.
/// Parameters: item - a Responses input item.
/// Returns: a chat message, or None for items Chat Completions cannot express.
fn message(item: &Value) -> Option<Value> {
    let fields = item.as_object()?;
    match item["type"].as_str() {
        Some("function_call") => Some(json!({
            "role": "assistant",
            "content": null,
            "tool_calls": [{
                "id": call_id(item),
                "type": "function",
                "function": {
                    "name": fields.get("name").cloned().unwrap_or_else(|| json!("")),
                    "arguments": fields.get("arguments").filter(|value| truthy(value)).cloned().unwrap_or_else(|| json!("")),
                },
            }],
        })),
        Some("function_call_output") => {
            let output = match fields.get("output") {
                None => String::new(),
                Some(Value::String(text)) => text.clone(),
                Some(other) => pyjson::dumps(other, None, true),
            };
            Some(json!({"role": "tool", "tool_call_id": call_id(item), "content": output}))
        }
        Some("reasoning") => None,
        _ => {
            let role = fields.get("role")?;
            let role = if role == "developer" { json!("system") } else { role.clone() };
            Some(json!({"role": role, "content": content_text(fields.get("content"))}))
        }
    }
}

/// Translate one function tool; Chat Completions nests its description.
/// Parameters: tool - a Responses tool.
/// Returns: the chat tool, or None for tools that are not functions.
fn chat_tool(tool: &Value) -> Option<Value> {
    if tool["type"] != "function" {
        return None;
    }
    if tool["function"].is_object() {
        return Some(json!({"type": "function", "function": tool["function"]}));
    }
    let field = |key: &str, default: Value| tool.get(key).cloned().unwrap_or(default);
    let parameters = tool.get("parameters").filter(|value| truthy(value)).cloned().unwrap_or_else(|| json!({}));
    Some(json!({"type": "function", "function": {
        "name": field("name", json!("")),
        "description": field("description", json!("")),
        "parameters": parameters,
    }}))
}

/// Translate a complete Responses request body.
/// Parameters: body - the request object Codex sent.
/// Returns: a streaming Chat Completions request for the same model.
pub fn responses_to_chat(body: &Map<String, Value>) -> Value {
    let mut messages = Vec::new();
    if let Some(Value::String(text)) = body.get("instructions") {
        if !text.is_empty() {
            messages.push(json!({"role": "system", "content": text}));
        }
    }
    match body.get("input") {
        Some(Value::String(text)) => messages.push(json!({"role": "user", "content": text})),
        Some(Value::Array(items)) => messages.extend(items.iter().filter_map(message)),
        _ => {}
    }
    eprintln!("responses_to_chat fields={} messages={}", body.len(), messages.len());
    let mut chat = json!({
        "model": body.get("model"),
        "messages": messages,
        "stream": true,
        // Without this the final usage chunk is missing and Codex counts 0 tokens.
        "stream_options": {"include_usage": true},
    });
    let tools: Vec<Value> =
        body.get("tools").and_then(Value::as_array).into_iter().flatten().filter_map(chat_tool).collect();
    let mut copies = vec![("temperature", "temperature"), ("top_p", "top_p"), ("max_output_tokens", "max_tokens")];
    if !tools.is_empty() {
        copies.splice(0..0, [("tool_choice", "tool_choice"), ("parallel_tool_calls", "parallel_tool_calls")]);
        chat["tools"] = Value::Array(tools);
    }
    for (source, target) in copies {
        if let Some(value) = body.get(source).filter(|value| !value.is_null()) {
            chat[target] = value.clone();
        }
    }
    eprintln!("responses_to_chat ok");
    chat
}
