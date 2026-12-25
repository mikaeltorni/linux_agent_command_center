//! Picks the text and pictures out of recorded message content.

use crate::clock::{iso_micros, iso_time, parse_iso};
use crate::nvidia_proxy::translate::truthy;
use crate::pytext::strip;
use serde_json::Value;

/// Numbers above this count milliseconds instead of seconds.
const MILLISECONDS_FROM: f64 = 1e10;
/// First second after the last year Python can show.
const END_OF_TIME: f64 = 253_402_300_800.0;
/// Names under which CLIs record a media type.
const MEDIA_TYPES: [&str; 5] = ["media_type", "mediaType", "mimeType", "mime_type", "mime"];
/// Names under which CLIs record where a picture is.
const LOCATIONS: [&str; 5] = ["source", "image_url", "url", "uri", "path"];

/// Write a field as text.
///
/// Parameters: value - JSON value.
/// Returns: its text, or empty text when it holds nothing.
pub fn plain(value: &Value) -> String {
    if !truthy(value) {
        return String::new();
    }
    value.as_str().map_or_else(|| value.to_string(), str::to_owned)
}

/// Read the visible text of a message, without images and tool results.
///
/// Parameters: content - text, one typed part or a list of parts.
/// Returns: the parts in order, one per line.
pub fn text(content: &Value) -> String {
    match content {
        Value::String(text) => strip(text).to_owned(),
        Value::Array(parts) => joined(parts),
        part => joined([part]),
    }
}

/// Read the visible text of message parts.
///
/// Parameters: parts - typed parts.
/// Returns: the text parts in order, one per line.
pub fn joined<'a>(parts: impl IntoIterator<Item = &'a Value>) -> String {
    let texts = parts.into_iter().map(|part| match part["type"].as_str() {
        Some("text" | "input_text" | "output_text") => plain(&part["text"]),
        _ => String::new(),
    });
    strip(&texts.filter(|text| !text.is_empty()).collect::<Vec<_>>().join("\n")).to_owned()
}

/// Write the time of a message.
///
/// Parameters: number - seconds or milliseconds since the epoch.
/// Returns: the ISO time in UTC, or empty text for an impossible time.
pub fn number_time(number: f64) -> String {
    let seconds = if number > MILLISECONDS_FROM { number / 1000.0 } else { number };
    if seconds > 0.0 && seconds < END_OF_TIME { iso_time(seconds) } else { String::new() }
}

/// Convert a recorded time to UTC.
///
/// Parameters: text - ISO time; one without a zone is already in UTC.
/// Returns: the ISO time, or empty text for other text.
pub fn text_time(text: &str) -> String {
    parse_iso(strip(text)).map(iso_micros).unwrap_or_default()
}

/// Convert the recorded time of a message to UTC.
///
/// Parameters: value - ISO time, seconds or milliseconds.
/// Returns: the ISO time, or empty text for an unknown time.
pub fn time(value: &Value) -> String {
    match value {
        Value::String(text) => text_time(text),
        Value::Number(number) => number_time(number.as_f64().unwrap_or_default()),
        _ => String::new(),
    }
}

/// Read the pictures of a message.
///
/// Parameters: content - text, one typed part or a list of parts.
/// Returns: one source per picture, empty where only its presence is recorded.
pub fn images(content: &Value) -> Vec<String> {
    let parts = content.as_array().map_or(std::slice::from_ref(content), Vec::as_slice);
    parts.iter().filter_map(image).collect()
}

/// Read one picture of a message.
///
/// Parameters: part - typed part.
/// Returns: its source, or None for anything but a picture.
fn image(part: &Value) -> Option<String> {
    let resource = &part["resource"];
    let is_picture = || plain(first(resource, &["mimeType", "mime_type"])).starts_with("image/");
    match part["type"].as_str()? {
        "image" => Some(source(part, "image/png")),
        "resource" if is_picture() => Some(source(resource, "image/png")),
        _ => None,
    }
}

/// Pick the first field that holds something.
///
/// Parameters: value - JSON object; keys - field names in order.
/// Returns: the field, or the last one when all are empty.
pub fn first<'a>(value: &'a Value, keys: &[&str]) -> &'a Value {
    let mut fields = keys.iter().map(|key| &value[*key]);
    fields.clone().find(|field| truthy(field)).or_else(|| fields.next_back()).unwrap_or(&Value::Null)
}

/// Read where an attachment comes from.
///
/// Parameters: value - path, URL, base64 record or file record; mime - media type when none is recorded.
/// Returns: a data URL, file URL or path, or empty text when none is recorded.
pub fn source(value: &Value, mime: &str) -> String {
    if let Value::String(text) = value {
        return text.clone();
    }
    let recorded = MEDIA_TYPES.iter().map(|key| plain(&value[key])).find(|text| !text.is_empty());
    let mime = recorded.as_deref().unwrap_or(mime);
    let payload = if truthy(&value["data"]) { &value["data"] } else { &value["blob"] };
    match payload.as_str() {
        Some(data) if data.starts_with("data:") => data.to_owned(),
        Some(data) => format!("data:{mime};base64,{data}"),
        None => LOCATIONS
            .iter()
            .filter(|key| !value[**key].is_null())
            .map(|key| source(&value[key], mime))
            .find(|text| !text.is_empty())
            .unwrap_or_default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// Only text parts are visible.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn joins_text_parts() {
        let parts = json!([{"type": "text", "text": " a"}, {"type": "tool", "text": "b"}, {"type": "input_text", "text": "c "}]);
        assert_eq!(text(&parts), "a\nc");
        assert_eq!(text(&json!(" plain ")), "plain");
        assert_eq!(text(&Value::Null), "");
    }

    /// A nested record keeps the outer media type.
    ///
    /// Parameters: None.
    /// Returns: None.
    #[test]
    fn finds_attachment_sources() {
        assert_eq!(source(&json!({"mime": "image/gif", "source": {"data": "QQ"}}), "image/png"), "data:image/gif;base64,QQ");
        assert_eq!(source(&json!({"url": "", "path": "/a.png"}), "image/png"), "/a.png");
        assert_eq!(source(&json!({}), "image/png"), "");
    }
}
