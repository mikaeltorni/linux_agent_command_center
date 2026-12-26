//! Parsing and formatting primitives for published AFK snapshots.

use super::allowance;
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
    /// Format published agent identity and phase rows.
    FormatStatus { snapshot: Value },
    /// Extract one provider account object.
    QuotaProvider { status: Value, provider: String },
    /// Resolve a restricted multi-account Codex identity badge.
    SessionIdentity {
        kind: String,
        instance: Value,
        instance_key: String,
        count: Value,
        restricted: Vec<String>,
    },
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
        Operation::FormatStatus { .. } => "format_status",
        Operation::QuotaProvider { .. } => "quota_provider",
        Operation::SessionIdentity { .. } => "session_identity",
    };
    eprintln!("afk::snapshot::answer action={action}");
    let result = match operation {
        Operation::ReadSnapshot { path } => read_snapshot(&path),
        Operation::IdleDelay { value, fallback } => idle_delay_or(&value, &fallback),
        Operation::TimeoutDelays { settings } => timeout_delays(&settings),
        Operation::InsetGeometry { geometry } => inset_geometry(&geometry),
        Operation::FiniteNumber { value } => finite_number(&value),
        Operation::ClipCardText { value, limit } => json!(clip_card_text(&value, limit)),
        Operation::FormatStatus { snapshot } => json!(format_status(&snapshot)),
        Operation::QuotaProvider { status, provider } => quota_provider(&status, &provider),
        Operation::SessionIdentity {
            kind,
            instance,
            instance_key,
            count,
            restricted,
        } => json!(session_identity(
            &kind,
            &instance,
            &instance_key,
            &count,
            &restricted,
        )),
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

/// Convert a published scalar using Python's display spelling.
/// Parameters: value - decoded publication field.
/// Returns: display text for strings, numbers, booleans, and null.
fn display_text(value: &Value) -> String {
    match value {
        Value::String(text) => text.clone(),
        Value::Bool(true) => "True".into(),
        Value::Bool(false) => "False".into(),
        Value::Null => "None".into(),
        other => other.to_string(),
    }
}

/// Read a truthy publication field as display text.
/// Parameters: row - published object; key - requested field.
/// Returns: the field's display text or an empty string.
fn display_field(row: &Value, key: &str) -> String {
    row.get(key)
        .filter(|value| pytext::truthy(value))
        .map(display_text)
        .unwrap_or_default()
}

/// Format published agent identities and phases.
/// Parameters: snapshot - decoded publisher document.
/// Returns: readable lines or the empty-state label.
fn format_status(snapshot: &Value) -> String {
    eprintln!("afk::snapshot::format_status snapshot=<redacted>");
    let rows = snapshot
        .get("entries")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter(|row| row.is_object());
    let lines = rows
        .map(|row| {
            let name = ["tmux_name", "key"]
                .into_iter()
                .filter_map(|key| row.get(key))
                .find(|value| pytext::truthy(value))
                .map(display_text)
                .unwrap_or_else(|| "Agent".into());
            let phase = row
                .get("phase")
                .filter(|value| pytext::truthy(value))
                .map(display_text)
                .unwrap_or_else(|| "UNKNOWN".into());
            let fields = ["kind", "project_path", "last_activity_ago"]
                .into_iter()
                .map(|key| display_field(row, key))
                .filter(|field| !field.is_empty())
                .collect::<Vec<_>>();
            std::iter::once(format!("{name}: {phase}"))
                .chain(fields)
                .collect::<Vec<_>>()
                .join(" · ")
        })
        .collect::<Vec<_>>();
    let result = if lines.is_empty() {
        "No agents".into()
    } else {
        lines.join("\n")
    };
    eprintln!("afk::snapshot::format_status result=<redacted>");
    result
}

/// Extract one provider's account object from a poller publication.
/// Parameters: status - taskbar status document; provider - provider key.
/// Returns: the account object or an empty object.
fn quota_provider(status: &Value, provider: &str) -> Value {
    eprintln!("afk::snapshot::quota_provider provider={provider:?}");
    let result = status
        .as_object()
        .and_then(|root| root.get("clis"))
        .and_then(Value::as_object)
        .and_then(|clis| clis.get(provider))
        .filter(|account| account.is_object())
        .cloned()
        .unwrap_or_else(|| json!({}));
    eprintln!("afk::snapshot::quota_provider result=<redacted>");
    result
}

/// Convert a JSON value using the adapter's Python int contract.
/// Parameters: value - account identifier or count.
/// Returns: a truncated integer, rejecting booleans and invalid values.
fn python_int(value: &Value) -> Option<i64> {
    match value {
        Value::Bool(_) | Value::Null | Value::Array(_) | Value::Object(_) => None,
        Value::Number(number) => number.as_i64().or_else(|| {
            number
                .as_f64()
                .filter(|number| number.is_finite())
                .map(|number| number as i64)
        }),
        Value::String(text) => text.trim().parse::<i64>().ok(),
    }
}

/// Resolve a Codex identity badge after account and restriction checks.
/// Parameters: kind - normalized provider; instance, instance_key, count - account fields; restricted - restricted ID spellings.
/// Returns: bare account number and color, or None.
fn session_identity(
    kind: &str,
    instance: &Value,
    instance_key: &str,
    count: &Value,
    restricted: &[String],
) -> Option<(String, String)> {
    eprintln!("afk::snapshot::session_identity kind={kind:?} instance_key={instance_key:?}");
    if pytext::strip(kind).to_lowercase() != "codex" {
        eprintln!("afk::snapshot::session_identity result=None");
        return None;
    }
    let index = python_int(instance);
    let total = python_int(count).unwrap_or(0);
    let result = index
        .and_then(|index| allowance::badge(&json!(index), total))
        .filter(|_| !restricted.iter().any(|key| key == instance_key))
        .map(|(label, color)| (label.trim_start_matches("CX").to_owned(), color));
    eprintln!("afk::snapshot::session_identity result={result:?}");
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

    /// Verify status formatting, provider extraction, and identity restrictions.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn preserves_snapshot_helper_decisions() {
        eprintln!("parameters=none");
        let document = json!({"entries": [
            {"tmux_name": "acc-one", "phase": "RUNNING", "kind": "codex"},
            {"key": "fallback"},
            "invalid"
        ]});
        assert_eq!(
            format_status(&document),
            "acc-one: RUNNING · codex\nfallback: UNKNOWN"
        );
        assert_eq!(format_status(&json!({})), "No agents");
        let status = json!({"clis": {"codex": {"enabled": true}, "vibe": []}});
        assert_eq!(quota_provider(&status, "codex"), json!({"enabled": true}));
        assert_eq!(quota_provider(&status, "vibe"), json!({}));
        assert_eq!(
            session_identity(" Codex ", &json!(2), "2", &json!(2), &[]),
            Some(("2".into(), "#a856e8".into()))
        );
        assert_eq!(
            session_identity("codex", &json!(2), "2", &json!(2), &["2".into()]),
            None
        );
        eprintln!("None");
    }
}
