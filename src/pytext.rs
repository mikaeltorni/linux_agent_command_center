//! Text rules of Python's `str`, for files the remaining Python code also reads.

/// Tell whether Python treats a character as whitespace.
/// Parameters: character - character to test.
/// Returns: true for Unicode whitespace and the ASCII separators Python adds.
pub fn is_space(character: char) -> bool {
    character.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&character)
}

/// Trim text the way `str.strip` does.
/// Parameters: text - any text.
/// Returns: the text without surrounding whitespace.
pub fn strip(text: &str) -> &str {
    text.trim_matches(is_space)
}

/// Split text the way `str.splitlines` does.
/// Parameters: text - any text.
/// Returns: the lines; a carriage return and newline pair adds an empty line.
pub fn lines(text: &str) -> impl Iterator<Item = &str> {
    text.split(|c| matches!(c, '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'))
}

/// Split text into lines as Python's `str.splitlines` does.
///
/// Parameters: text - any text.
/// Returns: the lines without their line ends.
pub fn split_lines(text: &str) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut rest = text;
    while !rest.is_empty() {
        let end = rest.find(|c| {
            matches!(c, '\n'..='\r' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}')
        });
        let Some(end) = end else {
            lines.push(rest);
            break;
        };
        lines.push(&rest[..end]);
        rest = &rest[end..];
        let width = if rest.starts_with("\r\n") { 2 } else { rest.chars().next().map_or(0, char::len_utf8) };
        rest = &rest[width..];
    }
    lines
}

/// Tell whether Python would treat a JSON value as true.
/// Parameters: value - JSON value.
/// Returns: false for null, false, zero and empty text or containers.
pub fn truthy(value: &serde_json::Value) -> bool {
    eprintln!("value=<private JSON>");
    use serde_json::Value;
    let result = match value {
        Value::Null => false,
        Value::Bool(flag) => *flag,
        Value::Number(number) => number.as_f64() != Some(0.0),
        Value::String(text) => !text.is_empty(),
        Value::Array(items) => !items.is_empty(),
        Value::Object(map) => !map.is_empty(),
    };
    eprintln!("result={result}");
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Line ends match Python's, without an extra last line.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn splits_lines_like_python() {
        assert_eq!(split_lines("a\r\nb\n\nc\u{2028}d\n"), ["a", "b", "", "c", "d"]);
        assert!(split_lines("").is_empty());
    }
}
