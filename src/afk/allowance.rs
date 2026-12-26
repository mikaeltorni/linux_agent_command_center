//! Quota rows for the desktop dashboard.
use super::rate::{self, Reading, NEUTRAL};
use crate::{
    pytext::truthy,
    quota::accounts::{identifier, weekly_label},
};
use serde_json::Value;

type Piece = (String, Option<String>, &'static str);
type Row = (String, String, Vec<Piece>);

/// Give each account a stable position in the blue to purple gradient.
/// Parameters: instance - account ID, count - registered account count.
/// Returns: optional numbered badge and color.
pub fn badge(instance: &Value, count: i64) -> Option<(String, String)> {
    eprintln!("instance={instance} count={count}");
    let result = identifier(Some(instance)).filter(|_| count > 1).map(|id| {
        let ratio = ((id - 1) as f64 / (count - 1) as f64).min(1.);
        let channel = |start: f64, end: f64| (start + (end - start) * ratio).round() as u8;
        (
            format!("CX{id}"),
            format!(
                "#{:02x}{:02x}{:02x}",
                channel(126., 168.),
                channel(200., 86.),
                channel(255., 232.)
            ),
        )
    });
    eprintln!("result={result:?}");
    result
}

/// Select active model pools for an allowance.
/// Parameters: active - account flag or active pool names, label - raw window name.
/// Returns: whether a rate belongs beside this window.
fn running(active: &Value, label: &str) -> bool {
    eprintln!("active={active} label={label}");
    let pool = if label.starts_with("Claude/GPT ") {
        "claude_gpt"
    } else {
        "gemini"
    };
    let result = active.as_bool().unwrap_or_else(|| {
        active
            .as_array()
            .is_some_and(|pools| pools.iter().any(|name| name == pool))
    });
    eprintln!("result={result}");
    result
}

/// Compose shared usage and forecast fields for a provider.
/// Parameters: account - published account, provider - provider key, now - sample epoch, active - activity flag or pools.
/// Returns: displayable windows in published order.
fn pieces(account: &Value, provider: &str, now: Option<f64>, active: &Value) -> Vec<Piece> {
    eprintln!("account=<quota> provider={provider} now={now:?} active={active}");
    let mut result = Vec::new();
    let pro = account["plan"]
        .as_str()
        .is_some_and(|plan| plan.trim().eq_ignore_ascii_case("pro"));
    for window in account["windows"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|w| w.is_object())
    {
        let label = window["label"]
            .as_str()
            .filter(|s| !s.is_empty())
            .unwrap_or(if provider == "vibe" { "month" } else { "limit" });
        let display = match (provider, label) {
            ("antigravity", "week") => "Gemini week",
            ("antigravity", "5h") => "Gemini 5h",
            _ => label,
        };
        let reading = Reading::from_window(
            window,
            now,
            truthy(&account["stale"]),
            running(active, label),
        );
        let (Some(text), percent) = rate::summary(&reading, display) else {
            continue;
        };
        let (detail, color) =
            if percent == Some(0) || (provider == "codex" && !pro && weekly_label(label)) {
                (None, NEUTRAL)
            } else {
                rate::detail(&reading)
            };
        result.push((text, detail, color));
        if provider == "vibe" {
            break;
        }
    }
    eprintln!("result={result:?}");
    result
}

/// Reject stale or incomplete publications before showing provider totals.
/// Parameters: account - provider snapshot.
/// Returns: true for current enabled readings.
fn current(account: &Value) -> bool {
    eprintln!("account=<quota>");
    let result = account["enabled"] != false
        && account["available"] == true
        && !truthy(&account["stale"])
        && !truthy(&account["error"]);
    eprintln!("result={result}");
    result
}

/// Format one shared provider row, including retry state when enabled.
/// Parameters: fields - provider key, account, time and activity.
/// Returns: optional display row.
pub fn provider(fields: &Value) -> Option<Row> {
    eprintln!("fields=<provider quota>");
    let provider = fields["provider"].as_str().unwrap_or_default();
    let (name, color) = match provider {
        "claude_code" => ("CC", "#e89b79"),
        "vibe" => ("Mistral Vibe", "#ffb46d"),
        "antigravity" => ("Antigravity", "#8ab4f8"),
        _ => {
            eprintln!("result=None");
            return None;
        }
    };
    let account = &fields["account"];
    let mut rows = if current(account) {
        pieces(account, provider, fields["now"].as_f64(), &fields["active"])
    } else {
        Vec::new()
    };
    if rows.is_empty() && provider != "vibe" && account["enabled"] == true {
        let message = if truthy(&account["error"]) {
            "Quota unavailable · retrying"
        } else {
            "Waiting for quota refresh"
        };
        rows.push((message.into(), None, NEUTRAL));
    }
    let result = (!rows.is_empty()).then(|| (name.into(), color.into(), rows));
    eprintln!("result={result:?}");
    result
}

/// Prepare one row per unrestricted Codex account.
/// Parameters: fields - Codex snapshot, registered count, active IDs, restrictions and time.
/// Returns: visible account rows or one unavailable row.
pub fn codex(fields: &Value) -> Vec<Row> {
    eprintln!("fields=<codex quota>");
    let root = &fields["account"];
    let instances = root["instances"].as_array().filter(|a| !a.is_empty());
    let accounts = instances
        .map(Vec::as_slice)
        .unwrap_or_else(|| std::slice::from_ref(root));
    let count = fields["count"]
        .as_i64()
        .unwrap_or(1)
        .max(accounts.len() as i64);
    let mut result = Vec::new();
    for account in accounts.iter().filter(|a| a.is_object()) {
        let default_id = Value::from(1);
        let fallback = if instances.is_none() {
            root.get("selected").unwrap_or(&default_id)
        } else {
            &Value::Null
        };
        let instance = account.get("id").unwrap_or(fallback);
        if fields["restricted"]
            .as_array()
            .is_some_and(|ids| ids.contains(instance))
        {
            continue;
        }
        let key = instance
            .as_str()
            .map(str::to_owned)
            .unwrap_or_else(|| instance.to_string());
        let active = fields["active"]
            .as_array()
            .is_some_and(|ids| ids.iter().any(|id| id == &key));
        let rows = pieces(
            account,
            "codex",
            fields["now"].as_f64(),
            &Value::Bool(active),
        );
        if !rows.is_empty() {
            let (name, color) = badge(&account["id"], count).unwrap_or_else(|| {
                let name = if account.get("id").is_some() {
                    format!("Codex {key}")
                } else {
                    "Codex".into()
                };
                (name, "#c0e1d6".into())
            });
            result.push((name, color, rows));
        }
    }
    if result.is_empty() {
        result.push((
            "Codex limits unavailable".into(),
            "#c0e1d6".into(),
            Vec::new(),
        ));
    }
    eprintln!("result={result:?}");
    result
}
