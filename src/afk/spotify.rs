//! Parse Spotify MPRIS playback metadata for the AFK indicator.

use crate::afk::unicode_names;
use crate::pytext;
use serde::Deserialize;
use serde_json::{json, Value};

/// One request from the Python Spotify adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Read ordered artist names from textual MPRIS metadata.
    Artists {
        metadata: String,
        unicode_version: Option<String>,
    },
    /// Decide the display title from a completed gdbus reply.
    Playback {
        returncode: i32,
        stdout: String,
        unicode_version: Option<String>,
    },
}

/// Answer one Spotify metadata request without logging song contents.
/// Parameters: operation - decoded action and arguments.
/// Returns: artist names or an optional display title.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::Artists { .. } => "artists",
        Operation::Playback { .. } => "playback",
    };
    eprintln!("afk::spotify::answer action={action}");
    let result = match operation {
        Operation::Artists {
            metadata,
            unicode_version,
        } => json!(spotify_artists(&metadata, unicode_version.as_deref())),
        Operation::Playback {
            returncode,
            stdout,
            unicode_version,
        } => json!(playback(returncode, &stdout, unicode_version.as_deref())),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::spotify::answer replied=true");
    reply
}

/// Read nonempty artist names in their published order.
/// Parameters: metadata - textual GVariant response; unicode_version - runtime Unicode data version.
/// Returns: stripped artist names, or an empty list for absent/malformed metadata.
fn spotify_artists(metadata: &str, unicode_version: Option<&str>) -> Vec<String> {
    eprintln!("afk::spotify::spotify_artists bytes={}", metadata.len());
    let result: Vec<String> = field_list(metadata, "xesam:artist", unicode_version)
        .unwrap_or_default()
        .iter()
        .map(|value| pytext::strip(value).to_owned())
        .filter(|value| !value.is_empty())
        .collect();
    eprintln!("afk::spotify::spotify_artists count={}", result.len());
    result
}

/// Convert a completed player reply into its optional display title.
/// Parameters: returncode - gdbus exit status; stdout - textual MPRIS reply; unicode_version - runtime Unicode data version.
/// Returns: artists and title, title alone, or None when not playing/untitled.
fn playback(returncode: i32, stdout: &str, unicode_version: Option<&str>) -> Option<String> {
    eprintln!(
        "afk::spotify::playback returncode={returncode} bytes={}",
        stdout.len()
    );
    if returncode != 0
        || field_string(stdout, "PlaybackStatus", unicode_version).as_deref() != Some("Playing")
    {
        eprintln!("afk::spotify::playback result=None");
        return None;
    }
    let title = field_string(stdout, "xesam:title", unicode_version)?;
    let title = pytext::strip(&title);
    if title.is_empty() || title == "Spotify Premium" {
        eprintln!("afk::spotify::playback result=None");
        return None;
    }
    let artists = spotify_artists(stdout, unicode_version);
    let result = if artists.is_empty() {
        title.to_owned()
    } else {
        format!("{} - {title}", artists.join(", "))
    };
    eprintln!("afk::spotify::playback result=Some(<redacted title>)");
    Some(result)
}

/// Find and decode one quoted MPRIS field.
/// Parameters: text - GVariant output; key - field name without quotes; unicode_version - runtime Unicode data version.
/// Returns: the decoded string and no position, or None when no valid field exists.
fn field_string(text: &str, key: &str, unicode_version: Option<&str>) -> Option<String> {
    field_candidates(text, key).find_map(|cursor| {
        let (value, end) = parse_quoted(text, cursor, unicode_version)?;
        expect_byte(text, end, b'>')?;
        Some(value)
    })
}

/// Find and decode one MPRIS list containing only quoted strings.
/// Parameters: text - GVariant output; key - field name without quotes; unicode_version - runtime Unicode data version.
/// Returns: decoded list values, or None when absent/malformed.
fn field_list(text: &str, key: &str, unicode_version: Option<&str>) -> Option<Vec<String>> {
    field_candidates(text, key).find_map(|cursor| {
        let (values, end) = parse_list(text, cursor, unicode_version)?;
        expect_byte(text, end, b'>')?;
        Some(values)
    })
}

/// Yield positions immediately after `<` for each quoted key occurrence.
/// Parameters: text - GVariant output; key - field name without quotes.
/// Returns: candidate value positions in source order.
fn field_candidates<'a>(text: &'a str, key: &'a str) -> impl Iterator<Item = usize> + 'a {
    text.match_indices(key).filter_map(move |(index, _)| {
        let before = index
            .checked_sub(1)
            .and_then(|at| text.as_bytes().get(at))
            .copied()?;
        let after = text.as_bytes().get(index + key.len()).copied()?;
        if !matches!(before, b'\'' | b'"') || !matches!(after, b'\'' | b'"') {
            return None;
        }
        let mut cursor = index + key.len() + 1;
        skip_space(text, &mut cursor);
        expect_byte(text, cursor, b':')?;
        cursor += 1;
        skip_space(text, &mut cursor);
        expect_byte(text, cursor, b'<')?;
        cursor += 1;
        Some(cursor)
    })
}

/// Parse a single- or double-quoted Python-style string literal.
/// Parameters: text - source; start - opening quote byte position; unicode_version - runtime Unicode data version.
/// Returns: decoded value and the byte after its closing quote.
fn parse_quoted(
    text: &str,
    start: usize,
    unicode_version: Option<&str>,
) -> Option<(String, usize)> {
    let quote = *text.as_bytes().get(start)?;
    if !matches!(quote, b'\'' | b'"') {
        return None;
    }
    let mut value = String::new();
    let mut cursor = start + 1;
    while cursor < text.len() {
        let character = text[cursor..].chars().next()?;
        if character == char::from(quote) {
            return Some((value, cursor + 1));
        }
        if character == '\n' || character == '\r' {
            return None;
        }
        if character != '\\' {
            value.push(character);
            cursor += character.len_utf8();
            continue;
        }
        let (escaped, end) = parse_escape(text, cursor, unicode_version)?;
        value.push_str(&escaped);
        cursor = end;
    }
    None
}

/// Decode one backslash escape in a quoted string.
/// Parameters: text - source; start - backslash byte position; unicode_version - runtime Unicode data version.
/// Returns: decoded fragment and the first unused byte position.
fn parse_escape(
    text: &str,
    start: usize,
    unicode_version: Option<&str>,
) -> Option<(String, usize)> {
    let escaped_at = start + 1;
    let escaped = text[escaped_at..].chars().next()?;
    let simple = match escaped {
        'n' => Some('\n'),
        't' => Some('\t'),
        'r' => Some('\r'),
        'b' => Some('\u{8}'),
        'f' => Some('\u{c}'),
        'v' => Some('\u{b}'),
        'a' => Some('\u{7}'),
        '\\' => Some('\\'),
        '\'' => Some('\''),
        '"' => Some('"'),
        _ => None,
    };
    if let Some(character) = simple {
        return Some((character.to_string(), escaped_at + escaped.len_utf8()));
    }
    if escaped == '\n' {
        return Some((String::new(), escaped_at + 1));
    }
    if escaped == '\r' {
        let mut end = escaped_at + 1;
        if text[end..].starts_with('\n') {
            end += 1;
        }
        return Some((String::new(), end));
    }
    let (digits, radix) = match escaped {
        'x' => (2, 16),
        'u' => (4, 16),
        'U' => (8, 16),
        '0'..='7' => (3, 8),
        _ => (0, 0),
    };
    if digits > 0 {
        let start_digits = if radix == 8 {
            escaped_at
        } else {
            escaped_at + 1
        };
        let (code, end) = parse_number(text, start_digits, digits, radix)?;
        return Some((char::from_u32(code)?.to_string(), end));
    }
    if escaped == 'N' {
        let (character, end) = unicode_names::parse_named_escape(unicode_version?, text, start)?;
        return Some((character.to_string(), end));
    }
    Some((format!("\\{escaped}"), escaped_at + escaped.len_utf8()))
}

/// Parse a bracketed list of adjacent or comma-separated quoted strings.
/// Parameters: text - source; start - opening bracket position; unicode_version - runtime Unicode data version.
/// Returns: decoded strings and the byte after the closing bracket.
fn parse_list(
    text: &str,
    start: usize,
    unicode_version: Option<&str>,
) -> Option<(Vec<String>, usize)> {
    expect_byte(text, start, b'[')?;
    let mut values = Vec::new();
    let mut cursor = start + 1;
    let mut separated = false;
    loop {
        skip_space(text, &mut cursor);
        if expect_byte(text, cursor, b']').is_some() {
            return Some((values, cursor + 1));
        }
        let (value, end) = parse_quoted(text, cursor, unicode_version)?;
        if separated || values.is_empty() {
            values.push(value);
        } else if let Some(previous) = values.last_mut() {
            previous.push_str(&value);
        }
        cursor = end;
        skip_space(text, &mut cursor);
        if expect_byte(text, cursor, b',').is_some() {
            cursor += 1;
            separated = true;
        } else if expect_byte(text, cursor, b']').is_some() {
            return Some((values, cursor + 1));
        } else {
            separated = false;
        }
    }
}

/// Parse fixed-width hexadecimal or octal digits.
/// Parameters: text - source; start - first digit; count - maximum digits; radix - 8 or 16.
/// Returns: the numeric code and first unused byte position.
fn parse_number(text: &str, start: usize, count: usize, radix: u32) -> Option<(u32, usize)> {
    let mut value = 0_u32;
    let mut cursor = start;
    for _ in 0..count {
        let digit = text.as_bytes().get(cursor).copied()?;
        let digit = match digit {
            b'0'..=b'9' => u32::from(digit - b'0'),
            b'a'..=b'f' if radix == 16 => u32::from(digit - b'a') + 10,
            b'A'..=b'F' if radix == 16 => u32::from(digit - b'A') + 10,
            _ => break,
        };
        if digit >= radix {
            break;
        }
        value = value.checked_mul(radix)?.checked_add(digit)?;
        cursor += 1;
    }
    if cursor == start || (radix == 16 && cursor - start != count) {
        None
    } else {
        Some((value, cursor))
    }
}

/// Skip Python-compatible Unicode whitespace.
/// Parameters: text - source; cursor - current byte position, updated in place.
/// Returns: None.
fn skip_space(text: &str, cursor: &mut usize) {
    while let Some(character) = text[*cursor..].chars().next() {
        if !pytext::is_space(character) {
            break;
        }
        *cursor += character.len_utf8();
    }
}

/// Check one expected ASCII byte.
/// Parameters: text - source; cursor - byte position; expected - required byte.
/// Returns: the byte when present and equal, otherwise None.
fn expect_byte(text: &str, cursor: usize, expected: u8) -> Option<u8> {
    let actual = text.as_bytes().get(cursor).copied()?;
    (actual == expected).then_some(actual)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify playback decisions, artist order and Python-style escapes.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn parses_playback_and_escaped_artists() {
        eprintln!("parameters=none");
        let reply = r"({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'A\n\u00e9'>, 'xesam:artist': <[' Artist ', 'A\x2db']>}>},)";
        assert_eq!(
            playback(0, reply, None).as_deref(),
            Some("Artist, A-b - A\né")
        );
        assert_eq!(playback(0, &reply.replace("Playing", "Paused"), None), None);
        assert_eq!(playback(1, reply, None), None);
        assert_eq!(
            spotify_artists("{'xesam:artist': <[]>}", None),
            Vec::<String>::new()
        );
        let named = r"({'PlaybackStatus': <'Playing'>, 'Metadata': <{'xesam:title': <'\N{LATIN SMALL LETTER A}'>, 'xesam:artist': <['\N{LATIN SMALL LETTER A}']>}>},)";
        assert_eq!(playback(0, named, Some("15.0.0")).as_deref(), Some("a - a"));
        assert_eq!(playback(0, named, Some("15.1.0")).as_deref(), Some("a - a"));
        assert_eq!(playback(0, named, None), None);
        eprintln!("None");
    }
}
