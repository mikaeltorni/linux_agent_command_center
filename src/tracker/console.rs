//! Console rows and metric display for tracker sessions.
use super::{commands::shown, lmstudio};
use crate::{clock, project};
use serde::Deserialize;
use serde_json::{json, Value};
use std::fmt::Write;

/// Supply the configured provider names to console and registration callers.
/// Parameters: none.
/// Returns: display names by agent kind.
pub fn displays() -> Value {
    eprintln!("parameters=none");
    let result = json!({
        "antigravity": "Google Antigravity",
        "vibe": "Mistral Vibe",
        "codex": "Codex Agent",
        "qwen": "Local",
        "api": "API",
        "claude": "Claude Agent",
        "cline": "Cline Agent",
        "grok": "Grok Agent",
        "openrouter": "OpenRouter",
        "nvidia": "NVIDIA",
        "opencode": "OpenCode"
    });
    eprintln!("result=<provider displays>");
    result
}

/// One metric requested by a compatibility caller.
#[derive(Deserialize)]
#[serde(tag = "metric", rename_all = "snake_case")]
pub enum Metric {
    Count { value: Value },
    Percent { value: Value },
    Tps { value: Value },
    Duration { started_at: Option<String> },
    Usage { usage: Value },
    Kind { usage: Value, kind: String },
    Model { models: Value, agent: Value },
}

/// Format or select one metric.
/// Parameters: metric - decoded metric and inputs.
/// Returns: console text or the selected counters.
pub fn metric(metric: Metric) -> Value {
    eprintln!("metric=<redacted>");
    let result = match metric {
        Metric::Count { value } => json!(lmstudio::count(&value)),
        Metric::Percent { value } => json!(percent(&value)),
        Metric::Tps { value } => json!(lmstudio::throughput(&value)),
        Metric::Duration { started_at } => json!(duration(started_at.as_deref())),
        Metric::Usage { usage } => json!(usage_summary(&usage)),
        Metric::Kind { usage, kind } => usage.get(kind).cloned().unwrap_or_else(|| json!({})),
        Metric::Model { models, agent } => {
            model(&models, &agent).cloned().unwrap_or_else(|| json!({}))
        }
    };
    eprintln!("result=<redacted metric>");
    result
}

/// Select the model associated with a tracked agent.
/// Parameters: models - process counters; agent - session metadata.
/// Returns: matching model record when available.
fn model<'a>(models: &'a Value, agent: &Value) -> Option<&'a Value> {
    eprintln!("models=<redacted> agent=<redacted>");
    let result = agent["lmstudio_model"]
        .as_str()
        .filter(|s| !s.is_empty())
        .and_then(|id| models.get(id));
    eprintln!("result=<redacted model>");
    result
}

/// Format a rate limit percentage.
/// Parameters: value - numeric or text percentage.
/// Returns: rounded percentage or question mark.
fn percent(value: &Value) -> String {
    eprintln!("value=<redacted metric>");
    let result = lmstudio::numeric(value)
        .map(|n| format!("{n:.0}%"))
        .unwrap_or_else(|| "?".into());
    eprintln!("result={result}");
    result
}

/// Format a row of available usage counters.
/// Parameters: usage - current counters and limits.
/// Returns: a comma separated summary or unavailable marker.
fn usage_summary(usage: &Value) -> String {
    eprintln!("usage=<redacted>");
    let mut parts = Vec::new();
    for (field, label) in [("last_token_usage", "last"), ("total_token_usage", "total")] {
        let count = &usage[field]["total_tokens"];
        if !count.is_null() {
            parts.push(format!("{label} {} tok", lmstudio::count(count)));
        }
    }
    let context = &usage["model_context_window"];
    if !context.is_null() {
        parts.push(format!("ctx {}", lmstudio::count(context)));
    }
    for (field, label) in [("primary", "p"), ("secondary", "s")] {
        let used = &usage["rate_limits"][field]["used_percent"];
        if !used.is_null() {
            parts.push(format!("{label} {}", percent(used)));
        }
    }
    let result = if parts.is_empty() {
        "usage n/a".into()
    } else {
        parts.join(", ")
    };
    eprintln!("result={result}");
    result
}

/// Format elapsed time for an aware ISO timestamp.
/// Parameters: started_at - session start with offset.
/// Returns: elapsed hours and minutes, minutes and seconds, seconds or unknown.
fn duration(started_at: Option<&str>) -> String {
    eprintln!("started_at={started_at:?}");
    let result = started_at
        .filter(|s| s.get(10..).is_some_and(|t| t.contains(['+', '-', 'Z'])))
        .and_then(clock::parse_iso)
        .map(|start| {
            let elapsed = (clock::now_micros() - start).max(0) / 1_000_000;
            match elapsed {
                3600.. => format!("{}h {}m", elapsed / 3600, elapsed / 60 % 60),
                60.. => format!("{}m {}s", elapsed / 60, elapsed % 60),
                _ => format!("{elapsed}s"),
            }
        })
        .unwrap_or_else(|| "unknown".into());
    eprintln!("result={result}");
    result
}

/// Render the ordered session rows for a console refresh.
/// Parameters: agents - visible sessions; usage - per-kind counters; models - per-model statistics; displays - configured names.
/// Returns: console lines including trailing line breaks.
pub fn lines(agents: &[Value], usage: &Value, models: &Value, displays: &Value) -> String {
    eprintln!("agents=<redacted> usage=<redacted> models=<redacted> displays=<redacted>");
    let mut result = String::new();
    for agent in agents {
        let kind = agent["kind"].as_str().unwrap_or("codex");
        let display = agent["agent_display"]
            .as_str()
            .filter(|s| !s.is_empty())
            .or_else(|| displays[kind].as_str())
            .or_else(|| displays["codex"].as_str())
            .unwrap_or("Codex Agent");
        let cwd = agent["cwd"].as_str().unwrap_or("");
        let path = agent["project_path"]
            .as_str()
            .filter(|s| !s.is_empty())
            .unwrap_or(cwd);
        let name = agent["project_name"]
            .as_str()
            .filter(|s| !s.is_empty())
            .map(str::to_owned)
            .unwrap_or_else(|| project::answer(&project::Query::Name { path: path.into() }));
        let pid = shown(&agent["pid"]);
        let age = duration(agent["started_at"].as_str());
        let label = agent
            .get("label")
            .map(shown)
            .unwrap_or_else(|| "Agent".into());
        let tokens = usage_summary(&usage[kind]);
        let stats = lmstudio::summary(model(models, agent).unwrap_or(&Value::Null));
        writeln!(result,"- {name} ({display}, pid {pid}, {age}) {path}\n  label {label}; command cwd {cwd}\n  {tokens}; {stats}").unwrap();
    }
    eprintln!("result=<redacted console rows>");
    result
}
