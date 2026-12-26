//! Text rules of Python's `str`, for files the remaining Python code also reads.

pub(crate) mod printable;

use serde::Deserialize;
use serde_json::{Number, Value};
use std::io;

/// Environment input selecting the Python Unicode data used by standalone native formatting.
pub const UNICODE_VERSION_ENV: &str = "ACC_PYTHON_UNICODE_VERSION";

/// Python Unicode data versions with generated printability tables.
#[derive(Clone, Copy, Debug, Deserialize)]
pub enum UnicodeVersion {
    /// Python 3.12 / Unicode 15.0.0.
    #[serde(rename = "15.0.0")]
    V15_0,
    /// Python 3.13 / Unicode 15.1.0.
    #[serde(rename = "15.1.0")]
    V15_1,
    /// Python 3.14 / Unicode 16.0.0.
    #[serde(rename = "16.0.0")]
    V16_0,
}

impl UnicodeVersion {
    /// Read an explicit version, rejecting missing and unknown values without a fallback.
    /// Parameters: none; reads `ACC_PYTHON_UNICODE_VERSION`.
    /// Returns: the selected table version or an invalid-input error.
    pub fn from_env() -> io::Result<Self> {
        let missing = || {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                format!("{UNICODE_VERSION_ENV} must be set to 15.0.0, 15.1.0, or 16.0.0"),
            )
        };
        let value = std::env::var(UNICODE_VERSION_ENV).map_err(|_| missing())?;
        if value.is_empty() {
            return Err(missing());
        }
        match value.as_str() {
            "15.0.0" => Ok(Self::V15_0),
            "15.1.0" => Ok(Self::V15_1),
            "16.0.0" => Ok(Self::V16_0),
            _ => Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                format!("unsupported {UNICODE_VERSION_ENV}={value:?}; expected 15.0.0, 15.1.0, or 16.0.0"),
            )),
        }
    }
}

/// Render a JSON value with Python's scalar and nested container spelling.
/// Parameters: value - JSON value; version - explicitly selected Unicode data.
/// Returns: the Python repr text for that runtime.
pub fn repr(value: &Value, version: UnicodeVersion) -> String {
    match value {
        Value::Null => "None".into(),
        Value::Bool(flag) => {
            if *flag {
                "True".into()
            } else {
                "False".into()
            }
        }
        Value::Number(number) => number_repr(number),
        Value::String(text) => quote(text, version),
        Value::Array(items) => format!(
            "[{}]",
            items
                .iter()
                .map(|value| repr(value, version))
                .collect::<Vec<_>>()
                .join(", ")
        ),
        Value::Object(fields) => format!(
            "{{{}}}",
            fields
                .iter()
                .map(|(key, value)| format!("{}: {}", quote(key, version), repr(value, version)))
                .collect::<Vec<_>>()
                .join(", "),
        ),
    }
}

/// Render a scalar without requiring Unicode table selection.
/// Parameters: value - possible scalar JSON value.
/// Returns: null/bool/number repr text, or None for strings and containers.
pub fn scalar_repr(value: &Value) -> Option<String> {
    match value {
        Value::Null => Some("None".into()),
        Value::Bool(flag) => Some(if *flag { "True".into() } else { "False".into() }),
        Value::Number(number) => Some(number_repr(number)),
        _ => None,
    }
}

/// Render a JSON number after Python's int/float parsing and str conversion.
/// Parameters: number - stored JSON number.
/// Returns: integer text or Python-compatible float text.
fn number_repr(number: &Number) -> String {
    let raw = number.to_string();
    if raw == "-0" {
        return "0".into();
    }
    if !raw.contains(['.', 'e', 'E']) {
        return raw;
    }
    let Ok(value) = raw.parse::<f64>() else {
        return raw;
    };
    if value.is_nan() {
        return "nan".into();
    }
    if value.is_infinite() {
        return if value.is_sign_negative() {
            "-inf".into()
        } else {
            "inf".into()
        };
    }
    let mut buffer = zmij::Buffer::new();
    let formatted = buffer.format_finite(value);
    if let Some((mantissa, exponent)) = formatted.split_once('e') {
        if let Ok(exponent) = exponent.parse::<i32>() {
            return format!(
                "{mantissa}e{}{:02}",
                if exponent < 0 { '-' } else { '+' },
                exponent.abs()
            );
        }
    }
    // zmij keeps the 10^-5 decade fixed and does not pad one-digit exponents;
    // Python uses scientific notation below 10^-4 and at least two digits.
    let (sign, unsigned) = formatted
        .strip_prefix('-')
        .map_or(("", formatted), |text| ("-", text));
    if let Some(digits) = unsigned.strip_prefix("0.0000") {
        if digits
            .as_bytes()
            .first()
            .is_some_and(|digit| *digit != b'0')
        {
            let (first, rest) = digits.split_at(1);
            let mantissa = if rest.is_empty() {
                first.to_string()
            } else {
                format!("{first}.{rest}")
            };
            return format!("{sign}{mantissa}e-05");
        }
    }
    formatted.to_string()
}

/// Quote text with Python repr's quote choice, escapes and Unicode printability.
/// Parameters: text - array item or object key; version - explicitly selected Unicode data.
/// Returns: the quoted text for that runtime.
fn quote(text: &str, version: UnicodeVersion) -> String {
    let quote = if text.contains('\'') && !text.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut result = String::new();
    result.push(quote);
    for character in text.chars() {
        match character {
            '\\' => result.push_str("\\\\"),
            '\n' => result.push_str("\\n"),
            '\r' => result.push_str("\\r"),
            '\t' => result.push_str("\\t"),
            character if character == quote => {
                result.push('\\');
                result.push(character);
            }
            character if !printable::is_printable(character, version) => {
                let code = character as u32;
                if code <= 0xff {
                    result.push_str(&format!("\\x{code:02x}"));
                } else if code <= 0xffff {
                    result.push_str(&format!("\\u{code:04x}"));
                } else {
                    result.push_str(&format!("\\U{code:08x}"));
                }
            }
            character => result.push(character),
        }
    }
    result.push(quote);
    result
}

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
    text.split(|c| {
        matches!(
            c,
            '\n' | '\r' | '\u{b}' | '\u{c}' | '\u{1c}'
                ..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'
        )
    })
}

/// Split text into lines as Python's `str.splitlines` does.
///
/// Parameters: text - any text.
/// Returns: the lines without their line ends.
pub fn split_lines(text: &str) -> Vec<&str> {
    let mut lines = Vec::new();
    let mut rest = text;
    while !rest.is_empty() {
        let end = rest.find(
            |c| matches!(c, '\n'..='\r' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'),
        );
        let Some(end) = end else {
            lines.push(rest);
            break;
        };
        lines.push(&rest[..end]);
        rest = &rest[end..];
        let width = if rest.starts_with("\r\n") {
            2
        } else {
            rest.chars().next().map_or(0, char::len_utf8)
        };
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
        assert_eq!(
            split_lines("a\r\nb\n\nc\u{2028}d\n"),
            ["a", "b", "", "c", "d"]
        );
        assert!(split_lines("").is_empty());
    }
}
