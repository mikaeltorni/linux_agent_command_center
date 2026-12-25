//! JSON text in the layout of Python's `json.dumps`.
//!
//! Files shared with the remaining Python code, and text that reaches a model,
//! keep the separators and ASCII escapes they always had.

use serde_json::Value;
use std::fmt::Write;

/// Serialize a value the way `json.dumps` does.
/// Parameters: value - JSON value; indent - spaces per level, or None for one line; ascii - escape non-ASCII text.
/// Returns: the JSON text without a trailing newline.
pub fn dumps(value: &Value, indent: Option<usize>, ascii: bool) -> String {
    let mut out = String::new();
    render(value, indent, ascii, 0, &mut out);
    out
}

/// Append one value and its children.
/// Parameters: value - JSON value; indent - spaces per level; ascii - escape non-ASCII text; depth - nesting level; out - destination text.
/// Returns: None.
fn render(value: &Value, indent: Option<usize>, ascii: bool, depth: usize, out: &mut String) {
    match value {
        Value::Array(items) => {
            out.push('[');
            for (index, item) in items.iter().enumerate() {
                separate(index, indent, depth + 1, out);
                render(item, indent, ascii, depth + 1, out);
            }
            close(']', items.is_empty(), indent, depth, out);
        }
        Value::Object(map) => {
            out.push('{');
            for (index, (key, item)) in map.iter().enumerate() {
                separate(index, indent, depth + 1, out);
                quote(key, ascii, out);
                out.push_str(": ");
                render(item, indent, ascii, depth + 1, out);
            }
            close('}', map.is_empty(), indent, depth, out);
        }
        Value::String(text) => quote(text, ascii, out),
        other => out.push_str(&other.to_string()),
    }
}

/// Start a child value, after a comma for all but the first.
/// Parameters: index - child position; indent - spaces per level; depth - child nesting level; out - destination text.
/// Returns: None.
fn separate(index: usize, indent: Option<usize>, depth: usize, out: &mut String) {
    if index > 0 {
        out.push_str(if indent.is_some() { "," } else { ", " });
    }
    newline(indent, depth, out);
}

/// End a container, on its own line when it had children.
/// Parameters: bracket - closing bracket; empty - whether it had no children; indent - spaces per level; depth - container nesting level; out - destination text.
/// Returns: None.
fn close(bracket: char, empty: bool, indent: Option<usize>, depth: usize, out: &mut String) {
    if !empty {
        newline(indent, depth, out);
    }
    out.push(bracket);
}

/// Start an indented line when indentation is on.
/// Parameters: indent - spaces per level; depth - nesting level; out - destination text.
/// Returns: None.
fn newline(indent: Option<usize>, depth: usize, out: &mut String) {
    if let Some(width) = indent {
        out.push('\n');
        out.push_str(&" ".repeat(width * depth));
    }
}

/// Append one quoted JSON string.
/// Parameters: text - raw text; ascii - escape non-ASCII text; out - destination text.
/// Returns: None.
fn quote(text: &str, ascii: bool, out: &mut String) {
    let quoted = Value::from(text).to_string();
    if !ascii {
        return out.push_str(&quoted);
    }
    let mut units = [0u16; 2];
    for character in quoted.chars() {
        if matches!(character, ' '..='~') {
            out.push(character);
        } else {
            for unit in character.encode_utf16(&mut units) {
                let _ = write!(out, "\\u{unit:04x}");
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Both layouts match text captured from Python's json.dumps.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn matches_python_layouts() {
        let value = json!({"a": [1, 2.0, null], "é😀": {"b": "x\n\"", "e": [], "o": {}}});
        assert_eq!(
            dumps(&value, None, true),
            r#"{"a": [1, 2.0, null], "\u00e9\ud83d\ude00": {"b": "x\n\"", "e": [], "o": {}}}"#
        );
        assert_eq!(
            dumps(&json!({"a": [1], "é": {}}), Some(2), false),
            "{\n  \"a\": [\n    1\n  ],\n  \"é\": {}\n}"
        );
    }
}
