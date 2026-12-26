//! Reads from the quota status when a blocked agent may work again.

use crate::nvidia_proxy::translate::truthy;
use crate::pytext;
use crate::tracker::Object;
use serde_json::Value;

/// Window labels in the order in which they matter: the short ones first.
const LABELS: [&[&str]; 2] = [&["5h", "rolling", "week", "24h"], &["day", "month"]];

/// Find out until when an account is blocked.
///
/// Parameters: status - published quotas; kind - agent kind; instance - Codex account number, or empty; now - epoch seconds.
/// Returns: the end in epoch seconds, zero when a credit limit has no end, or None when the account may work.
pub fn blocked_until(status: &Object, kind: &str, instance: &str, now: f64) -> Option<f64> {
    let kind = pytext::strip(kind).to_lowercase();
    let name = match kind.as_str() {
        "claude" => "claude_code",
        "opencode" => "opencode_go",
        "codex" | "vibe" | "grok" | "openrouter" | "antigravity" => &kind,
        _ => return None,
    };
    let programs = status.get("clis")?;
    let free = (kind == "opencode").then(|| free_entry(programs)).flatten();
    let entry = free.or_else(|| programs.get(name)?.as_object())?;
    if entry.get("enabled") == Some(&Value::Bool(false)) {
        return None;
    }
    let account = account(entry, instance);
    if account.get("credits").and_then(|credits| credits.get("blocked")).is_some_and(truthy) {
        return Some(0.0);
    }
    let used_up = account.get("windows")?.as_array()?.iter().filter_map(|window| {
        let label = window.get("label")?.as_str()?;
        let rank = LABELS.iter().position(|labels| labels.contains(&label))?;
        let end = number(window.get("resets_at")?)?;
        // A window that has already ended is full again.
        (end > now && number(window.get("used_percent")?)? == 100.0).then_some((rank, end))
    });
    used_up.min_by(|left, right| left.0.cmp(&right.0).then(left.1.total_cmp(&right.1))).map(|(_, end)| end)
}

/// Find the free tier of OpenCode, which replaces the paid plan while it is in use.
///
/// Parameters: programs - quotas by program.
/// Returns: its quota, or None when it is not in use.
fn free_entry(programs: &Value) -> Option<&Object> {
    let free = programs.get("opencode_free")?.as_object()?;
    let on = |name: &str| free.get(name) == Some(&Value::Bool(true));
    let measured = free.get("windows").and_then(Value::as_array).is_some_and(|windows| !windows.is_empty());
    (on("available") && on("free_tier") && !free.get("stale").is_some_and(truthy) && measured).then_some(free)
}

/// Choose the account of a program.
///
/// Parameters: entry - quota of the program; instance - account number, or empty.
/// Returns: that account, else the selected one, else the program itself.
fn account<'a>(entry: &'a Object, instance: &str) -> &'a Object {
    let rows: Vec<&Object> = entry.get("instances").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_object).collect();
    let wanted = pytext::strip(instance).parse::<i64>().ok().filter(|id| *id != 0);
    let id = |row: &Object| row.get("id").and_then(number).map(|id| id as i64);
    wanted
        .and_then(|wanted| rows.iter().find(|row| id(row) == Some(wanted)))
        .or_else(|| rows.iter().find(|row| row.get("selected").is_some_and(truthy)))
        .map_or(entry, |row| row)
}

/// Read a number that may be written as text.
///
/// Parameters: value - JSON value.
/// Returns: the number, or None for anything else.
pub fn number(value: &Value) -> Option<f64> {
    value.as_f64().or_else(|| pytext::strip(value.as_str()?).parse().ok())
}
