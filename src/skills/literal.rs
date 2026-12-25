//! Tool results, which some Codex versions record as Python literals.
use regex_lite::Regex;
use serde_json::{Map, Value};
use std::sync::LazyLock;

/// Exit status in a plain text result.
static EXIT_TEXT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"Process exited with code (\d+)").expect("valid pattern"));

/// Tell whether every reported exit status is zero.
///
/// Parameters: output - tool result.
/// Returns: false also when no status is reported.
pub fn succeeded(output: &Value) -> bool {
    let decoded;
    let value = match output {
        Value::String(text) => match serde_json::from_str(text).ok().or_else(|| parse(text)) {
            Some(value) => {
                decoded = value;
                &decoded
            }
            None => return EXIT_TEXT.captures(text).is_some_and(|status| &status[1] == "0"),
        },
        other => other,
    };
    let zero = |status: &Value| status.as_f64() == Some(0.0) || *status == false;
    match value {
        Value::Object(fields) => fields.get("exit_code").is_some_and(zero),
        Value::Array(items) => {
            let mut statuses = items
                .iter()
                .filter(|item| item["type"] == "text" || item["type"] == "input_text")
                .filter_map(|item| serde_json::from_str::<Value>(item["text"].as_str()?).ok())
                .filter_map(|fields| fields.get("exit_code").map(zero))
                .peekable();
            statuses.peek().is_some() && statuses.all(|success| success)
        }
        _ => false,
    }
}

/// Decode a Python literal of dictionaries, lists, strings, numbers and constants.
///
/// Parameters: text - literal.
/// Returns: the value, or None for other text.
pub fn parse(text: &str) -> Option<Value> {
    let mut reader = Reader { rest: text };
    let value = reader.value(0)?;
    reader.rest.trim_start().is_empty().then_some(value)
}

/// Deepest nesting that is read, which bounds the stack.
const MAX_DEPTH: usize = 100;

/// Unread part of a literal.
struct Reader<'a> {
    rest: &'a str,
}

impl Reader<'_> {
    /// Skip spaces and then one expected character.
    ///
    /// Parameters: character - expected character.
    /// Returns: whether it was there.
    fn take(&mut self, character: char) -> bool {
        self.rest = self.rest.trim_start();
        let rest = self.rest.strip_prefix(character);
        self.rest = rest.unwrap_or(self.rest);
        rest.is_some()
    }

    /// Read one value.
    ///
    /// Parameters: depth - nesting so far.
    /// Returns: the value, or None for text that is no literal.
    fn value(&mut self, depth: usize) -> Option<Value> {
        if depth > MAX_DEPTH {
            return None;
        }
        if self.take('{') {
            let mut fields = Map::new();
            while !self.take('}') {
                let key = self.value(depth + 1)?;
                if !self.take(':') {
                    return None;
                }
                let value = self.value(depth + 1)?;
                fields.insert(key.as_str().map_or_else(|| key.to_string(), str::to_owned), value);
                if !self.take(',') {
                    return self.take('}').then_some(fields.into());
                }
            }
            return Some(fields.into());
        }
        if self.take('[') {
            let mut items = Vec::new();
            while !self.take(']') {
                items.push(self.value(depth + 1)?);
                if !self.take(',') {
                    return self.take(']').then_some(items.into());
                }
            }
            return Some(items.into());
        }
        if self.take('\'') {
            return self.string('\'').map(Value::from);
        }
        if self.take('"') {
            return self.string('"').map(Value::from);
        }
        let end = self.rest.find(|c: char| !c.is_ascii_alphanumeric() && !"+-.".contains(c)).unwrap_or(self.rest.len());
        let (word, rest) = self.rest.split_at(end);
        self.rest = rest;
        match word {
            "None" => Some(Value::Null),
            "True" => Some(true.into()),
            "False" => Some(false.into()),
            "null" | "true" | "false" => None,
            _ => serde_json::from_str(word).ok(),
        }
    }

    /// Read a string after its opening quote.
    ///
    /// Parameters: quote - closing quote.
    /// Returns: the text, or None for an open string or a wrong escape.
    fn string(&mut self, quote: char) -> Option<String> {
        let mut text = String::new();
        let mut characters = self.rest.chars();
        loop {
            match characters.next()? {
                end if end == quote => break,
                '\n' => return None,
                '\\' => match characters.next()? {
                    '\n' => {}
                    'n' => text.push('\n'),
                    't' => text.push('\t'),
                    'r' => text.push('\r'),
                    'a' => text.push('\x07'),
                    'b' => text.push('\x08'),
                    'f' => text.push('\x0c'),
                    'v' => text.push('\x0b'),
                    same @ ('\\' | '\'' | '"') => text.push(same),
                    kind @ ('x' | 'u' | 'U') => {
                        let digits = match kind {
                            'x' => 2,
                            'u' => 4,
                            _ => 8,
                        };
                        let code = characters.as_str().get(..digits)?;
                        let code = code.bytes().all(|b| b.is_ascii_hexdigit()).then(|| u32::from_str_radix(code, 16))?;
                        // Half of a surrogate pair has no text in Rust.
                        text.push(char::from_u32(code.ok()?).unwrap_or(char::REPLACEMENT_CHARACTER));
                        characters.nth(digits - 1);
                    }
                    first @ '0'..='7' => {
                        let mut code = first.to_digit(8)?;
                        for _ in 0..2 {
                            let Some(digit) = characters.clone().next().and_then(|c| c.to_digit(8)) else { break };
                            code = code * 8 + digit;
                            characters.next();
                        }
                        text.push(char::from_u32(code)?);
                    }
                    other => text.extend(['\\', other]),
                },
                other => text.push(other),
            }
        }
        self.rest = characters.as_str();
        Some(text)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Each form of a result gives its status.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_every_result_form() {
        for good in ["{\"exit_code\": 0}", "{'a': (None), 'exit_code': 0}", "Process exited with code 0\nx"] {
            assert_eq!(succeeded(&json!(good)), !good.contains('('), "{good}");
        }
        assert!(succeeded(&json!([{"type": "text", "text": "{\"exit_code\":0}"}])));
        assert!(succeeded(&json!("[{'type': 'text', 'text': '{\"exit_code\":0}'}]")));
        assert!(!succeeded(&json!("{'exit_code': 1}")) && !succeeded(&json!("done")) && !succeeded(&json!([])));
    }

    /// Escapes decode as in Python.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn decodes_escapes() {
        assert_eq!(parse(r"'\x41\u00e9\101\n\q'"), Some(json!("Aé A\n\\q".replace(' ', ""))));
        assert_eq!(parse("'a' + 'b'"), None);
    }
}
