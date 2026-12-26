//! Color decisions for AFK workflow progress segments.

use serde::Deserialize;
use serde_json::{json, Number, Value};
use std::collections::BTreeMap;

/// One shared workflow span supplied by the Python span owner.
#[derive(Debug, Deserialize)]
pub struct Span {
    start: Value,
    end: Value,
    phase: String,
    status: String,
}

/// One request from the Python workflow-formatting adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Blend a phase color toward the card background.
    DimHex {
        base: String,
        alpha: Number,
        background: String,
    },
    /// Choose colors for spans calculated by the shared workflow owner.
    Segments {
        spans: Vec<Span>,
        phase_hex: BTreeMap<String, String>,
        question: bool,
    },
}

/// Answer one workflow-formatting request.
/// Parameters: operation - decoded action and arguments.
/// Returns: the helper's JSON-compatible result or a color parsing error.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::DimHex { .. } => "dim_hex",
        Operation::Segments { .. } => "segments",
    };
    eprintln!("afk::workflow_format::answer action={action}");
    let result = match operation {
        Operation::DimHex {
            base,
            alpha,
            background,
        } => dim_hex(&base, alpha.as_f64().unwrap_or_default(), &background)
            .map(|value| json!(value)),
        Operation::Segments {
            spans,
            phase_hex,
            question,
        } => segments(&spans, &phase_hex, question).map(|value| json!(value)),
    };
    let reply = match result {
        Ok(result) => json!({"result": result, "events": []}),
        Err(error) => json!({"error": error}),
    };
    eprintln!("afk::workflow_format::answer replied=true");
    reply
}

/// Decode a #rrggbb color into RGB channels.
/// Parameters: value - published color string.
/// Returns: three RGB channels or a parsing error.
fn hex_rgb(value: &str) -> Result<[i64; 3], String> {
    eprintln!("afk::workflow_format::hex_rgb value={value:?}");
    let bytes = value.as_bytes();
    if bytes.len() != 7 || bytes[0] != b'#' || !bytes[1..].iter().all(u8::is_ascii_hexdigit) {
        return Err(format!("invalid #rrggbb color: {value:?}"));
    }
    let channels = (0..3)
        .map(|index| i64::from_str_radix(&value[1 + index * 2..3 + index * 2], 16))
        .collect::<Result<Vec<_>, _>>()
        .map_err(|error| error.to_string())?;
    let result = [channels[0], channels[1], channels[2]];
    eprintln!("afk::workflow_format::hex_rgb result={result:?}");
    Ok(result)
}

/// Blend one color toward a background with Python's ties-to-even rounding.
/// Parameters: base - foreground color; alpha - retained intensity; background - target color.
/// Returns: the blended #rrggbb color or a parsing error.
fn dim_hex(base: &str, alpha: f64, background: &str) -> Result<String, String> {
    eprintln!(
        "afk::workflow_format::dim_hex base={base:?} alpha={alpha} background={background:?}"
    );
    let foreground = hex_rgb(base)?;
    let background = hex_rgb(background)?;
    let channels = (0..3)
        .map(|index| {
            (background[index] as f64 + (foreground[index] - background[index]) as f64 * alpha)
                .round_ties_even() as i64
        })
        .collect::<Vec<_>>();
    let result = format!("#{:02x}{:02x}{:02x}", channels[0], channels[1], channels[2]);
    eprintln!("afk::workflow_format::dim_hex result={result:?}");
    Ok(result)
}

/// Color shared spans without changing their endpoints or order.
/// Parameters: spans - calculated geometry and status; phase_hex - shared phase palette; question - whether a question is active.
/// Returns: start, end and color for every span, or a parsing error.
fn segments(
    spans: &[Span],
    phase_hex: &BTreeMap<String, String>,
    question: bool,
) -> Result<Vec<Value>, String> {
    eprintln!(
        "afk::workflow_format::segments spans={} question={question}",
        spans.len()
    );
    let result = spans
        .iter()
        .map(|span| {
            let base = phase_hex
                .get(&span.phase)
                .map(String::as_str)
                .unwrap_or("#303440");
            let color = if question && span.status == "in_progress" {
                "#5ca8ff".to_owned()
            } else if matches!(span.status.as_str(), "complete" | "in_progress") {
                base.to_owned()
            } else {
                dim_hex(base, 0.35, "#142235")?
            };
            Ok(json!([span.start, span.end, color]))
        })
        .collect::<Result<Vec<_>, String>>()?;
    eprintln!("afk::workflow_format::segments result=<redacted>");
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify established dimming, ties-to-even rounding, and segment colors.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn preserves_workflow_color_decisions() {
        eprintln!("parameters=none");
        assert_eq!(dim_hex("#37d3be", 0.35, "#142235").unwrap(), "#206065");
        assert_eq!(dim_hex("#eeab57", 0.35, "#142235").unwrap(), "#605241");
        assert!(dim_hex("invalid", 0.35, "#142235").is_err());
        let palette = BTreeMap::from([
            ("Plan".into(), "#5ca8ff".into()),
            ("Write code".into(), "#37d3be".into()),
        ]);
        let spans = vec![
            Span {
                start: json!(0),
                end: json!(20.5),
                phase: "Plan".into(),
                status: "complete".into(),
            },
            Span {
                start: json!(22),
                end: json!(40),
                phase: "Write code".into(),
                status: "pending".into(),
            },
        ];
        assert_eq!(
            segments(&spans, &palette, false).unwrap(),
            vec![json!([0, 20.5, "#5ca8ff"]), json!([22, 40, "#206065"])]
        );
        eprintln!("None");
    }
}
