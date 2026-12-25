//! Finds the paths that executed tool calls name in transcript records.

use crate::pytext::is_space;
use regex_lite::Regex;
use serde_json::Value;
use std::sync::LazyLock;

static WORKDIR_JSON: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#""workdir"\s*:\s*"((?:\\.|[^"\\])*)""#).expect("valid pattern"));
static WORKDIR_SOURCE: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r#"\bworkdir\s*:\s*['"]([^'"]+)['"]"#).expect("valid pattern"));

/// Parse one JSON text, accepting what Python's reader accepts and serde does not.
///
/// Broken UTF-8 and unpaired surrogate escapes become replacement characters,
/// so one odd character does not hide a whole record.
///
/// Parameters: bytes - one JSON document.
/// Returns: the value, or None when the text is not JSON.
pub fn parse(bytes: &[u8]) -> Option<Value> {
    if let Ok(value) = serde_json::from_slice(bytes) {
        return Some(value);
    }
    let text = String::from_utf8_lossy(bytes);
    if matches!(text, std::borrow::Cow::Borrowed(_)) && !text.contains("\\u") {
        return None;
    }
    serde_json::from_str(&replace_lone_surrogates(&text)).ok()
}

/// Replace surrogate escapes that have no partner.
///
/// Parameters: text - JSON text.
/// Returns: the text with each lone escape written as `\ufffd`.
fn replace_lone_surrogates(text: &str) -> String {
    let unit = |at: usize| -> Option<u16> {
        let escape = text.as_bytes().get(at..at + 6)?;
        let digits = escape.strip_prefix(b"\\u")?;
        u16::from_str_radix(std::str::from_utf8(digits).ok()?, 16).ok()
    };
    let (mut out, mut at) = (String::with_capacity(text.len()), 0);
    while let Some(found) = text[at..].find('\\') {
        let start = at + found;
        out.push_str(&text[at..start]);
        let length = match unit(start) {
            Some(0xd800..=0xdbff) if matches!(unit(start + 6), Some(0xdc00..=0xdfff)) => 12,
            Some(0xd800..=0xdfff) => {
                out.push_str("\\ufffd");
                at = start + 6;
                continue;
            }
            // Step over the escaped character, so `\\u` is not read as an escape.
            _ => 1 + text[start + 1..].chars().next().map_or(0, char::len_utf8),
        };
        out.push_str(&text[start..start + length]);
        at = start + length;
    }
    out.push_str(&text[at..]);
    out
}

/// Parse a tool-input string that itself holds JSON.
///
/// Parameters: text - tool-input string.
/// Returns: the inner value, or None for text that cannot name a path that way.
fn nested(text: &str) -> Option<Value> {
    let first = text.trim_start_matches(is_space).chars().next()?;
    if matches!(first, '{' | '[' | '"') { parse(text.as_bytes()) } else { None }
}

/// Collect the absolute paths written anywhere in a tool input.
///
/// Parameters: value - tool input; out - receives the paths in reading order.
/// Returns: None.
pub fn absolute_paths(value: &Value, out: &mut Vec<String>) {
    match value {
        Value::Object(map) => map.values().for_each(|child| absolute_paths(child, out)),
        Value::Array(items) => items.iter().for_each(|child| absolute_paths(child, out)),
        Value::String(text) => {
            if let Some(inner) = nested(text) {
                absolute_paths(&inner, out);
            }
            scan_paths(text, out);
        }
        _ => {}
    }
}

/// Collect the absolute paths in plain text: `/[\w.][\w.@%+/-]*`.
///
/// Parameters: text - text to search; out - receives the paths.
/// Returns: None.
fn scan_paths(text: &str, out: &mut Vec<String>) {
    let word = |character: char| character.is_alphanumeric() || matches!(character, '_' | '.');
    let mut at = 0;
    while let Some(found) = memchr::memchr(b'/', &text.as_bytes()[at..]) {
        let start = at + found;
        at = start + 1;
        if !text[at..].chars().next().is_some_and(word) {
            continue;
        }
        let rest = &text[at..];
        let length = rest
            .find(|character: char| !(word(character) || matches!(character, '@' | '%' | '+' | '/' | '-')))
            .unwrap_or(rest.len());
        at += length;
        out.push(text[start..at].to_string());
    }
}

/// Collect the working directories a Codex tool input names.
///
/// Parameters: value - structured input or JavaScript source; out - receives them in reading order.
/// Returns: None.
fn workdirs(value: &Value, out: &mut Vec<String>) {
    match value {
        Value::Object(map) => {
            for (key, child) in map {
                if let (true, Value::String(path)) = (matches!(key.as_str(), "workdir" | "working_directory"), child) {
                    out.push(path.clone());
                }
                workdirs(child, out);
            }
        }
        Value::Array(items) => items.iter().for_each(|child| workdirs(child, out)),
        Value::String(text) => {
            if let Some(inner) = nested(text) {
                workdirs(&inner, out);
            }
            if memchr::memmem::find(text.as_bytes(), b"workdir").is_none() {
                return;
            }
            for found in WORKDIR_JSON.captures_iter(text) {
                let quoted = &found[1];
                out.push(serde_json::from_str(&format!("\"{quoted}\"")).unwrap_or_else(|_| quoted.to_string()));
            }
            out.extend(WORKDIR_SOURCE.captures_iter(text).map(|found| found[1].to_string()));
        }
        _ => {}
    }
}

/// Collect the paths of one Codex rollout record, from executed tool inputs only.
///
/// Command output has its own record type and is never read, so a printed
/// worktree list cannot claim the session.
///
/// Parameters: record - decoded rollout record; out - receives the paths in reading order.
/// Returns: None.
pub fn codex(record: &Value, out: &mut Vec<String>) {
    for source in [&record["payload"], record] {
        if source["type"] != "custom_tool_call" {
            continue;
        }
        for key in ["input", "cmd", "command", "workdir", "working_directory", "cwd"] {
            if let Some(value) = source.get(key) {
                workdirs(value, out);
                absolute_paths(value, out);
            }
        }
    }
}

/// Collect the paths of one Claude record: its tool inputs, then its directory.
///
/// Parameters: record - decoded record; out - receives the paths.
/// Returns: None.
pub fn claude(record: &Value, out: &mut Vec<String>) {
    let message = &record["message"];
    if message["role"] == "assistant" {
        for item in message["content"].as_array().into_iter().flatten().filter(|item| item["type"] == "tool_use") {
            absolute_paths(&item["input"], out);
        }
    }
    absolute_paths(&record["cwd"], out);
}

/// Collect the paths of one Grok record, without streamed results.
///
/// Parameters: record - decoded record; out - receives the paths.
/// Returns: None.
pub fn grok(record: &Value, out: &mut Vec<String>) {
    for call in record["tool_calls"].as_array().into_iter().flatten() {
        absolute_paths(&call["arguments"], out);
    }
    let holder = if record["params"].is_object() { &record["params"] } else { record };
    let update = &holder["update"];
    if update["sessionUpdate"] == "tool_call" {
        absolute_paths(&update["rawInput"], out);
    }
}

/// Collect the paths of one Vibe journal action or chunk entry.
///
/// Parameters: record - decoded record; out - receives the paths.
/// Returns: None.
pub fn vibe(record: &Value, out: &mut Vec<String>) {
    let payload = &record["payload"];
    if payload["kind"] == "tool" {
        let call = &payload["request"]["call"];
        if call.is_object() {
            absolute_paths(call, out);
        }
        return;
    }
    for part in record["message"]["content"].as_array().into_iter().flatten() {
        let arguments = &part["arguments"];
        if part["type"] == "tool_call" && arguments.is_object() {
            let value = &arguments["value"];
            absolute_paths(if value.is_object() { value } else { arguments }, out);
        }
    }
}

/// Collect the paths of one Antigravity planner record.
///
/// Parameters: record - decoded record; out - receives the paths.
/// Returns: None.
pub fn antigravity(record: &Value, out: &mut Vec<String>) {
    planner_calls(record).for_each(|call| absolute_paths(&call["args"], out));
}

/// Collect the files one Antigravity planner record edits.
///
/// Parameters: record - decoded record; out - receives the paths.
/// Returns: None.
pub fn antigravity_edits(record: &Value, out: &mut Vec<String>) {
    planner_calls(record)
        .filter(|call| call["name"] == "edit_file" || call["name"] == "write_file")
        .for_each(|call| absolute_paths(&call["args"]["Path"], out));
}

/// List the tool calls of a planner record.
///
/// Parameters: record - decoded Antigravity record.
/// Returns: its calls, empty for every other record type.
fn planner_calls(record: &Value) -> impl Iterator<Item = &Value> {
    let calls = if record["type"] == "PLANNER_RESPONSE" { record["tool_calls"].as_array() } else { None };
    calls.into_iter().flatten()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Paths end where Python's pattern ends them, also inside nested JSON.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_paths_like_python() {
        let mut found = Vec::new();
        absolute_paths(&json!({"a": "cd /tmp/é_1/x.y && ls //b/c-d; / /-no", "b": "{\"p\": \"/in\\u002fner\"}"}), &mut found);
        assert_eq!(found, ["/tmp/é_1/x.y", "/b/c-d", "/in/ner", "/in"]);
    }

    /// Lone surrogates and broken UTF-8 do not hide a record.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn repairs_odd_characters() {
        assert_eq!(parse(br#"{"a":"\ud83d\ude00 \ud83d \\ud83d"}"#), Some(json!({"a": "\u{1f600} \u{fffd} \\ud83d"})));
        assert_eq!(parse(b"{\"a\":\"\xff\"}"), Some(json!({"a": "\u{fffd}"})));
        assert_eq!(parse(b"{oops"), None);
    }

    /// JavaScript source and structured fields both name working directories.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_codex_inputs() {
        let mut found = Vec::new();
        codex(&json!({"payload": {"type": "custom_tool_call", "input": "exec({\"workdir\": \"sub\\u002fdir\", workdir: 'other'})", "cwd": "/w"}}), &mut found);
        assert_eq!(found, ["sub/dir", "other", "/w"]);
        found.clear();
        codex(&json!({"payload": {"type": "custom_tool_call_output", "input": "/w"}}), &mut found);
        assert!(found.is_empty());
    }
}
