//! Parse XInput raw-event streams into AFK activity and media signals.

use base64::{engine::general_purpose::STANDARD, Engine as _};
use serde::Deserialize;
use serde_json::{json, Number, Value};

/// One request from the Python desktop-media adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Parse all complete lines currently buffered.
    Drain {
        buffer: String,
        raw_key: bool,
        event_time: Option<String>,
        media_codes: Vec<u64>,
        now: Number,
    },
}

/// Answer one desktop-media request.
/// Parameters: operation - decoded action and arguments.
/// Returns: updated parser state and base64 signals, or a transport error.
pub fn answer(operation: Operation) -> Value {
    eprintln!("afk::media::answer action=drain");
    let Operation::Drain {
        buffer,
        raw_key,
        event_time,
        media_codes,
        now,
    } = operation;
    let decoded = match STANDARD.decode(buffer) {
        Ok(buffer) => buffer,
        Err(error) => return json!({"error": error.to_string()}),
    };
    let result = drain(
        &decoded,
        raw_key,
        event_time.as_deref(),
        &media_codes,
        now.as_f64().unwrap_or_default(),
    );
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::media::answer replied=true");
    reply
}

/// Parse complete XInput lines and retain the bounded incomplete suffix.
/// Parameters: buffer - raw bytes; raw_key - whether a raw key is active; event_time - decimal event milliseconds;
/// media_codes - recognized media keycodes; now - current monotonic seconds.
/// Returns: remaining buffer, raw-key state, event time and base64 signals.
fn drain(
    buffer: &[u8],
    mut raw_key: bool,
    event_time: Option<&str>,
    media_codes: &[u64],
    now: f64,
) -> Value {
    eprintln!(
        "afk::media::drain bytes={} raw_key={raw_key} media_codes={}",
        buffer.len(),
        media_codes.len(),
    );
    let mut lines: Vec<&[u8]> = buffer.split(|byte| *byte == b'\n').collect();
    let suffix = lines.pop().unwrap_or_default();
    let suffix = &suffix[suffix.len().saturating_sub(65_536)..];
    let mut owned_event_time = event_time.map(str::to_owned);
    let mut signals = Vec::new();
    for line in lines {
        if contains(line, b"EVENT type") {
            raw_key = contains(line, b"RawKeyPress") || contains(line, b"RawKeyRelease");
            owned_event_time = None;
        } else if raw_key {
            if let Some(value) = decimal_after(line, b"time:") {
                owned_event_time = Some(value);
            }
            if let Some(detail) = decimal_after(line, b"detail:") {
                if detail
                    .parse::<u64>()
                    .ok()
                    .is_some_and(|code| media_codes.contains(&code))
                {
                    let event = owned_event_time.as_deref().map(low_u32);
                    let now_millis = (now * 1000.0).trunc() as i128;
                    let age_millis =
                        event.map_or(0, |event| (now_millis - i128::from(event)) & 0xffff_ffff);
                    let age = age_millis as f64 / 1000.0;
                    let timestamp = if age <= 5.0 { now - age } else { now };
                    signals.push(STANDARD.encode(format!("media:{timestamp:.6}")));
                } else {
                    signals.push(STANDARD.encode(b"activity"));
                }
                raw_key = false;
            }
        }
    }
    let result = json!({
        "buffer": STANDARD.encode(suffix),
        "raw_key": raw_key,
        "event_time": owned_event_time,
        "signals": signals,
    });
    eprintln!(
        "afk::media::drain signals={} suffix={}",
        result["signals"].as_array().map_or(0, Vec::len),
        suffix.len()
    );
    result
}

/// Find a byte substring.
/// Parameters: haystack - line bytes; needle - text to find.
/// Returns: true when the substring occurs.
fn contains(haystack: &[u8], needle: &[u8]) -> bool {
    haystack
        .windows(needle.len())
        .any(|window| window == needle)
}

/// Read the first unsigned decimal integer after a key and whitespace.
/// Parameters: line - raw event line; key - field name including its colon.
/// Returns: decimal digits without converting them, preserving large values.
fn decimal_after(line: &[u8], key: &[u8]) -> Option<String> {
    let start = line.windows(key.len()).position(|window| window == key)? + key.len();
    let digits = line[start..]
        .iter()
        .skip_while(|byte| byte.is_ascii_whitespace())
        .copied();
    let digits: Vec<u8> = digits.take_while(u8::is_ascii_digit).collect();
    if digits.is_empty() {
        None
    } else {
        Some(String::from_utf8(digits).expect("ASCII digits"))
    }
}

/// Reduce decimal milliseconds modulo the X11 32-bit timestamp range.
/// Parameters: decimal - unsigned decimal event time.
/// Returns: the low 32 bits without a big-integer dependency.
fn low_u32(decimal: &str) -> u32 {
    decimal.bytes().fold(0_u32, |value, digit| {
        value.wrapping_mul(10).wrapping_add(u32::from(digit - b'0'))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify media timestamps, ordinary activity and incomplete-line bounds.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn parses_raw_key_events_and_bounded_suffix() {
        eprintln!("parameters=none");
        let result = drain(
            b"EVENT type 13 (RawKeyPress)\n time: 99000\n detail: 172\nEVENT type 13 (RawKeyPress)\n detail: 1\npartial",
            false,
            None,
            &[172],
            100.0,
        );
        assert_eq!(
            result["signals"],
            json!([
                STANDARD.encode(b"media:99.000000"),
                STANDARD.encode(b"activity")
            ])
        );
        assert_eq!(
            STANDARD.decode(result["buffer"].as_str().unwrap()).unwrap(),
            b"partial"
        );
        let long = vec![b'x'; 70_000];
        let result = drain(&long, false, None, &[], 100.0);
        assert_eq!(
            STANDARD
                .decode(result["buffer"].as_str().unwrap())
                .unwrap()
                .len(),
            65_536
        );
        eprintln!("None");
    }
}
