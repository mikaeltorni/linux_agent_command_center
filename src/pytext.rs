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
