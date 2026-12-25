//! Translate a Chat Completions stream into Responses events.

use super::translate::truthy;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::io::{self, BufRead};

/// One tool call assembled from stream fragments.
#[derive(Default)]
struct ToolCall {
    id: String,
    name: String,
    arguments: String,
}

/// A text item (reasoning or message) that grows while the stream runs.
#[derive(Default)]
struct TextItem {
    index: Option<u64>,
    text: String,
}

/// Builds the Responses events for one reply.
/// Items are numbered in order of first appearance; tool calls come last.
pub struct Translator {
    model: Value,
    id: String,
    next_index: u64,
    reasoning: TextItem,
    message: TextItem,
    calls: BTreeMap<i64, ToolCall>,
    usage: Value,
}

/// Frame one event for the wire.
/// Parameters: event - Responses event.
/// Returns: the server-sent event text.
pub fn frame(event: &Value) -> String {
    format!("data: {event}\n\n")
}

/// Read the next JSON chunk of an upstream stream, skipping other lines.
/// Parameters: reader - upstream body.
/// Returns: the chunk, None at the end or `[DONE]`, or a read error.
pub fn next_chunk(reader: &mut impl BufRead) -> io::Result<Option<Value>> {
    let mut line = Vec::new();
    loop {
        line.clear();
        if reader.read_until(b'\n', &mut line)? == 0 {
            return Ok(None);
        }
        let text = String::from_utf8_lossy(&line);
        let Some(payload) = text.trim().strip_prefix("data:").map(str::trim) else { continue };
        if payload == "[DONE]" {
            return Ok(None);
        }
        if let Ok(chunk) = serde_json::from_str(payload) {
            return Ok(Some(chunk));
        }
    }
}

impl Translator {
    /// Start a reply.
    /// Parameters: model - model to report; id - response identifier.
    /// Returns: a translator with no output yet.
    pub fn new(model: Value, id: &str) -> Self {
        eprintln!("Translator::new model={model} id={id}");
        Translator {
            model,
            id: id.to_string(),
            next_index: 0,
            reasoning: TextItem::default(),
            message: TextItem::default(),
            calls: BTreeMap::new(),
            usage: Value::Null,
        }
    }

    /// Build the opening event.
    /// Parameters: none.
    /// Returns: the response.created event.
    pub fn created(&self) -> Value {
        json!({"type": "response.created", "response": {
            "id": self.id, "object": "response", "status": "in_progress", "model": self.model,
        }})
    }

    /// Build the event that reports an error to Codex.
    /// Parameters: message - error text.
    /// Returns: the response.failed event.
    pub fn failed(&self, message: &str) -> Value {
        json!({"type": "response.failed", "response": {
            "id": self.id, "object": "response", "status": "failed", "model": self.model,
            "error": {"message": message},
        }})
    }

    /// Translate one upstream chunk.
    /// Parameters: chunk - parsed Chat Completions chunk.
    /// Returns: the events it produces, in order.
    pub fn chunk(&mut self, chunk: &Value) -> Vec<Value> {
        let mut events = Vec::new();
        if truthy(&chunk["usage"]) {
            self.usage = chunk["usage"].clone();
        }
        for choice in chunk["choices"].as_array().into_iter().flatten() {
            let delta = &choice["delta"];
            let text = |key: &str| delta[key].as_str().filter(|text| !text.is_empty());
            if let Some(text) = text("reasoning_content").or_else(|| text("reasoning")) {
                self.add_reasoning(text, &mut events);
            }
            if let Some(text) = text("content") {
                self.add_content(text, &mut events);
            }
            for call in delta["tool_calls"].as_array().into_iter().flatten() {
                self.add_call(call);
            }
        }
        events
    }

    /// Take the next output position.
    /// Parameters: none.
    /// Returns: the position.
    fn take_index(&mut self) -> u64 {
        self.next_index += 1;
        self.next_index - 1
    }

    /// Append reasoning text, opening its item first when needed.
    /// Parameters: text - new text; events - destination.
    /// Returns: None.
    fn add_reasoning(&mut self, text: &str, events: &mut Vec<Value>) {
        let item_id = format!("rs_{}", self.id);
        let index = self.reasoning.index.unwrap_or_else(|| {
            let index = self.take_index();
            events.push(json!({"type": "response.output_item.added", "output_index": index,
                "item": {"id": item_id, "type": "reasoning", "summary": []}}));
            index
        });
        self.reasoning.index = Some(index);
        self.reasoning.text.push_str(text);
        events.push(json!({"type": "response.reasoning_summary_text.delta", "item_id": item_id,
            "output_index": index, "summary_index": 0, "delta": text}));
    }

    /// Append answer text, opening its item first when needed.
    /// Parameters: text - new text; events - destination.
    /// Returns: None.
    fn add_content(&mut self, text: &str, events: &mut Vec<Value>) {
        let item_id = format!("msg_{}", self.id);
        let index = self.message.index.unwrap_or_else(|| {
            let index = self.take_index();
            events.push(json!({"type": "response.output_item.added", "output_index": index,
                "item": {"id": item_id, "type": "message", "status": "in_progress",
                    "role": "assistant", "content": []}}));
            index
        });
        self.message.index = Some(index);
        self.message.text.push_str(text);
        events.push(json!({"type": "response.output_text.delta", "item_id": item_id,
            "output_index": index, "content_index": 0, "delta": text}));
    }

    /// Merge one tool-call fragment.
    /// Parameters: part - fragment from the upstream delta.
    /// Returns: None.
    fn add_call(&mut self, part: &Value) {
        let call = self.calls.entry(part["index"].as_i64().unwrap_or(0)).or_default();
        let text = |value: &Value| value.as_str().filter(|text| !text.is_empty()).map(str::to_string);
        if let Some(id) = text(&part["id"]) {
            call.id = id;
        }
        if let Some(name) = text(&part["function"]["name"]) {
            call.name = name;
        }
        call.arguments.push_str(part["function"]["arguments"].as_str().unwrap_or(""));
    }

    /// Close every item and complete the reply.
    /// Parameters: none.
    /// Returns: the closing events, ending with response.completed.
    pub fn finish(self) -> Vec<Value> {
        let mut events = Vec::new();
        let mut output = Vec::new();
        if let Some(index) = self.reasoning.index {
            let item_id = format!("rs_{}", self.id);
            let item = json!({"id": item_id, "type": "reasoning",
                "summary": [{"type": "summary_text", "text": self.reasoning.text}]});
            events.push(json!({"type": "response.reasoning_summary_text.done", "item_id": item_id,
                "output_index": index, "summary_index": 0, "text": self.reasoning.text}));
            events.push(json!({"type": "response.output_item.done", "output_index": index, "item": item}));
            output.push(item);
        }
        if let Some(index) = self.message.index {
            let item_id = format!("msg_{}", self.id);
            let item = json!({"id": item_id, "type": "message", "status": "completed", "role": "assistant",
                "content": [{"type": "output_text", "text": self.message.text, "annotations": []}]});
            events.push(json!({"type": "response.output_text.done", "item_id": item_id,
                "output_index": index, "content_index": 0, "text": self.message.text}));
            events.push(json!({"type": "response.output_item.done", "output_index": index, "item": item}));
            output.push(item);
        }
        for (index, (key, call)) in (self.next_index..).zip(&self.calls) {
            let call_id = if call.id.is_empty() { format!("call_{}_{key}", self.id) } else { call.id.clone() };
            let item = json!({"id": format!("fc_{}_{key}", self.id), "type": "function_call",
                "status": "completed", "call_id": call_id, "name": call.name, "arguments": call.arguments});
            let mut added = item.clone();
            added["status"] = json!("in_progress");
            events.push(json!({"type": "response.output_item.added", "output_index": index, "item": added}));
            events.push(json!({"type": "response.output_item.done", "output_index": index, "item": item}));
            output.push(item);
        }
        eprintln!("Translator::finish items={}", output.len());
        let tokens = |key: &str| self.usage.get(key).cloned().unwrap_or_else(|| json!(0));
        events.push(json!({"type": "response.completed", "response": {
            "id": self.id, "object": "response", "status": "completed", "model": self.model, "output": output,
            "usage": {"input_tokens": tokens("prompt_tokens"), "output_tokens": tokens("completion_tokens"),
                "total_tokens": tokens("total_tokens")},
        }}));
        events
    }
}
