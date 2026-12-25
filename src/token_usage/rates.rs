//! Tokens per second, minute and hour of every CLI.

use serde_json::{json, Value};
use std::collections::HashMap;

/// The longest window, in seconds.
pub const HOUR: f64 = 3600.0;
const MINUTE: f64 = 60.0;

/// The shown CLIs in their order.
const KINDS: [(&str, &str); 11] = [
    ("claude", "Claude"),
    ("codex", "Codex"),
    ("grok", "Grok"),
    ("qwen", "Qwen"),
    ("openrouter", "OpenRouter"),
    ("nvidia", "NVIDIA"),
    ("opencode", "OpenCode"),
    ("antigravity", "Antigravity"),
    ("cline", "Cline"),
    ("api", "API"),
    ("vibe", "Vibe"),
];

/// Build the rate rows. A CLI without any report has no numbers.
///
/// Parameters: reports - time and generated tokens by CLI kind; now - epoch seconds.
/// Returns: one row for each shown CLI.
pub fn rows(reports: &HashMap<&str, Vec<(f64, i64)>>, now: f64) -> Value {
    let row = |(kind, label): (&str, &str)| {
        let within = |seconds: f64| {
            let reports = reports.get(kind)?.iter();
            Some(reports.filter(|(at, _)| now - seconds < *at && *at <= now).map(|(_, tokens)| tokens).sum::<i64>())
        };
        // A reply is reported once, at its end, so one second would only show spikes.
        json!({
            "kind": kind,
            "label": label,
            "tokens_per_second": within(MINUTE).map(|tokens| tokens as f64 / MINUTE),
            "tokens_per_minute": within(MINUTE),
            "tokens_per_hour": within(HOUR),
        })
    };
    KINDS.into_iter().map(row).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A window ends now and leaves out its start.
    ///
    /// Parameters: none.
    /// Returns: nothing.
    #[test]
    fn sums_windows() {
        let reports = [(1_000.0, 60), (940.0, 5), (1_001.0, 7), (-2_600.0, 9), (-2_599.0, 1)];
        let rows = rows(&HashMap::from([("codex", reports.to_vec()), ("grok", Vec::new())]), 1_000.0);
        assert_eq!(rows[1], json!({"kind": "codex", "label": "Codex", "tokens_per_second": 1.0, "tokens_per_minute": 60, "tokens_per_hour": 66}));
        assert_eq!((&rows[2]["tokens_per_hour"], &rows[0]["tokens_per_hour"]), (&json!(0), &json!(null)));
    }
}
