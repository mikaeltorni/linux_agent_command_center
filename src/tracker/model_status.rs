//! Console view of the taskbar publication.
use crate::{clock, pyjson};
use regex::Regex;
use serde_json::{json, Value};
use std::{path::Path, sync::LazyLock};

/// Read the taskbar document and supply defaults for older publishers.
/// Parameters: path - publication path; now - Unix time in microseconds.
/// Returns: status object suitable for display or JSON export.
pub fn read(path: &Path, now: i64) -> Value {
    eprintln!("path={path:?} now={now}");
    let mut fields = std::fs::read(path)
        .ok()
        .and_then(|bytes| serde_json::from_slice::<serde_json::Map<String, Value>>(&bytes).ok())
        .unwrap_or_else(|| {
            serde_json::Map::from_iter([("updated_at".into(), json!(clock::iso_micros(now)))])
        });
    for (field, default) in [
        ("providers", json!([])),
        ("harness_rates", json!([])),
        ("codex_instance_count", json!(1)),
        ("total_live", json!(0)),
        ("total_running", json!(0)),
    ] {
        fields.entry(field).or_insert(default);
    }
    eprintln!("result=<redacted publication>");
    Value::Object(fields)
}

/// Format a nonnegative timer in minutes or hours.
/// Parameters: seconds - whole seconds.
/// Returns: the display clock.
fn timer(seconds: i64) -> String {
    eprintln!("seconds={seconds}");
    let minutes = seconds / 60;
    let result = if minutes >= 60 {
        format!("{}:{:02}:{:02}", minutes / 60, minutes % 60, seconds % 60)
    } else {
        format!("{minutes}:{:02}", seconds % 60)
    };
    eprintln!("result={result}");
    result
}

/// Append an available numeric estimate, omitting diagnostic suffixes.
/// Parameters: text - formatted timer; estimate - published task estimate.
/// Returns: formatted countdown or elapsed time with optional forecast.
fn forecast(text: String, estimate: &Value) -> String {
    eprintln!("text={text} estimate=<redacted>");
    static LABEL: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^(~(?:[0-9]+h(?: [0-9]+m)?|[0-9]+m) left)(?: · .*)?$").unwrap()
    });
    let label = estimate["label"]
        .as_str()
        .unwrap_or_default()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    let result = match (estimate["status"].as_str(), LABEL.captures(&label)) {
        (Some("estimated" | "overrun"), Some(parts)) => format!("{text} · {}", &parts[1]),
        _ => text,
    };
    eprintln!("result={result}");
    result
}

/// Select the live clock, retry countdown or published phase for one agent.
/// Parameters: agent - published row; now - Unix time in microseconds.
/// Returns: the agent's phase label.
pub fn phase(agent: &Value, now: i64) -> String {
    eprintln!("agent=<redacted> now={now}");
    let name = agent["phase"]
        .as_str()
        .map(str::trim)
        .filter(|name| !name.is_empty())
        .unwrap_or("?")
        .to_uppercase();
    let timestamp = |field: &str| agent[field].as_str().and_then(clock::parse_iso);
    let remaining = timestamp("queued_reset_at").map(|reset| (reset - now) / 1_000_000);
    let paused = agent["paused_elapsed_seconds"]
        .as_i64()
        .filter(|seconds| *seconds >= 0 && agent["model_at_capacity"] == true);
    let estimate = &agent["task_time_estimate"];
    let result = if let Some(wait) = remaining.filter(|seconds| *seconds > 0) {
        forecast(format!("-{}", timer(wait)), estimate)
    } else if let Some(elapsed) = paused {
        format!("{name} · {}", timer(elapsed))
    } else if name != "RUNNING" {
        name
    } else if let Some(start) = timestamp("run_started_at") {
        forecast(timer((now - start).max(0) / 1_000_000), estimate)
    } else {
        "--:--".into()
    };
    eprintln!("result=<redacted phase>");
    result
}

/// Compact whole token counts, using one decimal below ten million and larger units.
/// Parameters: value - published count.
/// Returns: the number with a unit or n/a for unavailable data.
fn compact(value: &Value) -> String {
    eprintln!("value=<redacted counter>");
    let count = value
        .as_f64()
        .or_else(|| {
            value
                .as_str()?
                .trim()
                .parse::<i64>()
                .ok()
                .map(|number| number as f64)
        })
        .map(f64::trunc);
    let result = match count {
        Some(amount) if (0.0..1000.0).contains(&amount) => (amount as i64).to_string(),
        Some(amount) if amount >= 1000.0 => {
            let mut scaled = amount / 1000.0;
            let mut unit = 'k';
            for suffix in ['M', 'B', 'T'] {
                if scaled < 1000.0 {
                    break;
                }
                scaled /= 1000.0;
                unit = suffix;
            }
            if unit == 'k' || scaled >= 10.0 {
                format!("{scaled:.0}{unit}")
            } else {
                format!("{}{unit}", format!("{scaled:.1}").trim_end_matches(".0"))
            }
        }
        _ => "n/a".into(),
    };
    eprintln!("result={result}");
    result
}

/// Draw the console view without printing session data to diagnostics.
/// Parameters: payload - taskbar document; now - Unix time in microseconds.
/// Returns: formatted lines without a trailing newline.
pub fn render(payload: &Value, now: i64) -> String {
    eprintln!("payload=<redacted> now={now}");
    let rates: Vec<_> = payload["harness_rates"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|row| {
            row["tokens_per_minute"]
                .as_f64()
                .is_some_and(|number| number > 0.0)
        })
        .map(|row| {
            let label = row["label"]
                .as_str()
                .filter(|label| !label.is_empty())
                .or_else(|| row["kind"].as_str())
                .unwrap_or("?");
            let second = if row["tokens_per_second"].is_null() {
                "0".into()
            } else {
                compact(&row["tokens_per_second"])
            };
            format!(
                "{label} {second}/s {}/min {}/h",
                compact(&row["tokens_per_minute"]),
                compact(&row["tokens_per_hour"])
            )
        })
        .collect();
    let mut lines = Vec::new();
    if !rates.is_empty() {
        lines.push(format!("Rates: {}", rates.join("  ")));
    }
    let providers = payload["providers"]
        .as_array()
        .map(Vec::as_slice)
        .unwrap_or_default();
    if providers.is_empty() {
        lines.push("No agent terminals are running.".to_owned());
    }
    for provider in providers {
        let label = provider["label"].as_str().unwrap_or("?");
        let count = |field: &str| provider[field].as_u64().unwrap_or_default();
        lines.push(format!(
            "{label}: {} running / {} live",
            count("running"),
            count("live")
        ));
        for agent in provider["agents"].as_array().into_iter().flatten() {
            let field = |key: &str| agent[key].as_str().unwrap_or_default();
            let project = field("project_tag").trim();
            let gap = if project.is_empty() { "" } else { " " };
            lines.push(format!(
                "  {project}{gap}{:<12} {}",
                phase(agent, now),
                field("title")
            ));
            let path = field("worktree");
            if !path.is_empty() {
                let branch = field("branch");
                let suffix = if branch.is_empty() {
                    String::new()
                } else {
                    format!(" [{branch}]")
                };
                lines.push(format!("               {path}{suffix}"));
            }
        }
    }
    let result = lines.join("\n");
    eprintln!("result=<redacted status>");
    result
}

/// Print the monitor publication as plain text or sorted JSON.
/// Parameters: root - tracker state directory; raw - request JSON export.
/// Returns: success status.
pub fn show(root: &Path, raw: bool) -> u8 {
    eprintln!("root={root:?} raw={raw}");
    let now = clock::now_micros();
    let mut payload = read(&root.join("model_status_bar.json"), now);
    let text = if raw {
        payload.sort_all_objects();
        pyjson::dumps(&payload, Some(2), true)
    } else {
        render(&payload, now)
    };
    println!("{text}");
    eprintln!("result=0");
    0
}
