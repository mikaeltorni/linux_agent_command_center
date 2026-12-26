//! Parsing and formatting primitives for published AFK snapshots.

use crate::pytext;
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::PathBuf;

/// One request from the Python snapshot adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Read a JSON object, defaulting damaged/missing input to an empty object.
    ReadSnapshot { path: PathBuf },
    /// Select a positive integer delay or its fallback.
    IdleDelay { value: Value, fallback: Value },
    /// Read base and muted delays from settings.
    TimeoutDelays { settings: Value },
    /// Center a window at ninety percent of its monitor.
    InsetGeometry { geometry: String },
    /// Accept a finite JSON number.
    FiniteNumber { value: Value },
    /// Normalize and clip one card field by Unicode codepoints.
    ClipCardText { value: String, limit: i64 },
}

/// Answer one snapshot-primitive request.
/// Parameters: operation - decoded action and arguments.
/// Returns: the primitive's JSON-compatible result.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::ReadSnapshot { .. } => "read_snapshot",
        Operation::IdleDelay { .. } => "idle_delay",
        Operation::TimeoutDelays { .. } => "timeout_delays",
        Operation::InsetGeometry { .. } => "inset_geometry",
        Operation::FiniteNumber { .. } => "finite_number",
        Operation::ClipCardText { .. } => "clip_card_text",
    };
    eprintln!("afk::snapshot::answer action={action}");
    let result = match operation {
        Operation::ReadSnapshot { path } => read_snapshot(&path),
        Operation::IdleDelay { value, fallback } => idle_delay_or(&value, &fallback),
        Operation::TimeoutDelays { settings } => timeout_delays(&settings),
        Operation::InsetGeometry { geometry } => inset_geometry(&geometry),
        Operation::FiniteNumber { value } => finite_number(&value),
        Operation::ClipCardText { value, limit } => json!(clip_card_text(&value, limit)),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::snapshot::answer replied=true");
    reply
}

/// Read a published object, tolerating missing or malformed data.
/// Parameters: path - snapshot file.
/// Returns: the decoded object or an empty object.
fn read_snapshot(path: &PathBuf) -> Value {
    eprintln!("afk::snapshot::read_snapshot path={}", path.display());
    let result = std::fs::read_to_string(path)
        .ok()
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .filter(|value| value.is_object())
        .unwrap_or_else(|| json!({}));
    eprintln!(
        "afk::snapshot::read_snapshot keys={}",
        result.as_object().map_or(0, serde_json::Map::len)
    );
    result
}

/// Use a positive integer delay or its configured fallback.
/// Parameters: value - candidate; fallback - default delay.
/// Returns: the accepted candidate or fallback, preserving integer size.
fn idle_delay_or(value: &Value, fallback: &Value) -> Value {
    eprintln!("afk::snapshot::idle_delay_or value={value} fallback={fallback}");
    let valid = value.as_number().is_some_and(|number| {
        let text = number.to_string();
        text.bytes().all(|byte| byte.is_ascii_digit())
            && text.bytes().any(|byte| matches!(byte, b'1'..=b'9'))
    });
    let result = if valid {
        value.clone()
    } else {
        fallback.clone()
    };
    eprintln!("afk::snapshot::idle_delay_or result={result}");
    result
}

/// Read base and muted monitor-standing delays.
/// Parameters: settings - decoded settings value.
/// Returns: base delay and muted candidate.
fn timeout_delays(settings: &Value) -> Value {
    eprintln!("afk::snapshot::timeout_delays settings=<redacted>");
    let empty = json!({});
    let settings = settings
        .as_object()
        .filter(|_| settings.is_object())
        .unwrap_or_else(|| empty.as_object().unwrap());
    let base = idle_delay_or(
        settings.get("afk_timeout_seconds").unwrap_or(&Value::Null),
        &json!(300),
    );
    let muted = idle_delay_or(
        settings
            .get("afk_muted_timeout_seconds")
            .unwrap_or(&Value::Null),
        &base,
    );
    let result = json!([base, muted]);
    eprintln!("afk::snapshot::timeout_delays result={result}");
    result
}

/// Center a window at ninety percent of the monitor dimensions.
/// Parameters: geometry - X11 geometry string.
/// Returns: centered geometry and dimensions, or two nulls for invalid input.
fn inset_geometry(geometry: &str) -> Value {
    eprintln!("afk::snapshot::inset_geometry geometry={geometry:?}");
    let expression =
        regex_lite::Regex::new(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$").expect("valid geometry regex");
    let result = expression.captures(geometry).map_or_else(
        || json!([null, null]),
        |captures| {
            let numbers: Option<Vec<i64>> = (1..=4)
                .map(|index| captures[index].parse::<i64>().ok())
                .collect();
            let Some([width, height, x, y]) = numbers.as_deref() else {
                return json!([null, null]);
            };
            let inner_width = (*width as f64 * 0.9).round_ties_even() as i64;
            let inner_height = (*height as f64 * 0.9).round_ties_even() as i64;
            let left = x + (width - inner_width).div_euclid(2);
            let top = y + (height - inner_height).div_euclid(2);
            json!([
                format!("{inner_width}x{inner_height}{left:+}{top:+}"),
                [inner_width, inner_height]
            ])
        },
    );
    eprintln!("afk::snapshot::inset_geometry result={result}");
    result
}

/// Accept a finite numeric field, rejecting booleans and non-numbers.
/// Parameters: value - decoded JSON field.
/// Returns: a finite float or null.
fn finite_number(value: &Value) -> Value {
    eprintln!("afk::snapshot::finite_number value={value}");
    let result = value
        .as_number()
        .and_then(|number| number.as_f64())
        .filter(|number| number.is_finite())
        .map_or(Value::Null, |number| json!(number));
    eprintln!("afk::snapshot::finite_number result={result}");
    result
}

/// Fit a card field on one line while indicating omitted text.
/// Parameters: value - field text; limit - maximum Python-style character count.
/// Returns: normalized text, shortened with an ellipsis when necessary.
fn clip_card_text(value: &str, limit: i64) -> String {
    eprintln!(
        "afk::snapshot::clip_card_text characters={} limit={limit}",
        value.chars().count()
    );
    let text = value
        .split(pytext::is_space)
        .filter(|part| !part.is_empty())
        .collect::<Vec<_>>()
        .join(" ");
    let length = text.chars().count() as i64;
    if length <= limit {
        eprintln!("afk::snapshot::clip_card_text result=<unchanged>");
        return text;
    }
    let endpoint = limit - 1;
    let end = if endpoint < 0 {
        (length + endpoint).max(0)
    } else {
        endpoint.min(length)
    } as usize;
    let mut result: String = text.chars().take(end).collect();
    result = result.trim_end_matches(pytext::is_space).to_owned();
    result.push('…');
    eprintln!(
        "afk::snapshot::clip_card_text result_chars={}",
        result.chars().count()
    );
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify delay types, ties-to-even geometry and codepoint clipping.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn preserves_python_primitive_edges() {
        eprintln!("parameters=none");
        assert_eq!(idle_delay_or(&json!(true), &json!(300)), json!(300));
        assert_eq!(idle_delay_or(&json!(10), &json!(300)), json!(10));
        assert_eq!(
            inset_geometry("1920x1080+10-20"),
            json!(["1728x972+106+34", [1728, 972]])
        );
        assert_eq!(inset_geometry("5x5+0+0"), json!(["4x4+0+0", [4, 4]]));
        assert_eq!(clip_card_text("abcdef🙂", 4), "abc…");
        assert_eq!(clip_card_text("abc", 0), "ab…");
        eprintln!("None");
    }
}
