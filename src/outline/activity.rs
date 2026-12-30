//! Pick one terminal clock for each outline and render it with the native display rules.
use crate::monitor_trace as eprintln;
use super::{glow::Rgb, label};
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Number, Value};
use std::collections::HashMap;

#[derive(Deserialize)]
pub struct Palette {
    idle: Rgb,
    goal: Rgb,
    run: Rgb,
    reset: Rgb,
    categories: HashMap<String, Rgb>,
}

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Time {
        mode: label::Mode,
        since: i64,
        now: Number,
    },
    Compact {
        seconds: i64,
    },
    Clock {
        seconds: i64,
    },
    Forecast {
        estimate: Value,
    },
    Counts {
        token: String,
        unpushed: i64,
        behind: i64,
    },
    Banners {
        rows: Vec<Value>,
        now: Number,
        colors: Palette,
    },
}

/// Filter published forecasts before rendering an active clock.
/// Parameters: estimate - published status and label.
/// Returns: numeric remaining time without diagnostic suffixes.
pub(crate) fn forecast_label(estimate: &Value) -> Option<String> {
    eprintln!("estimate=<forecast>");
    let result = match estimate["status"].as_str() {
        Some("estimated" | "overrun") => estimate["label"].as_str().and_then(label::estimate),
        _ => None,
    };
    eprintln!("result={result:?}");
    result
}

/// Select a live, paused, queued or idle clock for one terminal.
/// Parameters: row - normalized terminal fields; now - current epoch; colors - configured palette.
/// Returns: banner fields and ordering instant, or no usable clock.
fn banner(row: &Value, now: f64, colors: &Palette) -> Option<(Value, i64)> {
    eprintln!("row=<terminal> now={now} colors=<palette>");
    let epoch = |key: &str| row[key].as_i64().unwrap_or_default();
    let reset = epoch("queued_reset_at");
    let run = epoch("run_started_at");
    let active = if row["goal_active"] == true {
        colors.goal
    } else {
        colors.run
    };
    let forecast = || forecast_label(&row["task_time_estimate"]).unwrap_or_default();
    let result = if reset as f64 > now {
        Some((
            json!({"since":reset,"rgb":colors.reset,"waiting_reset":true,"estimate_label":forecast()}),
            reset,
        ))
    } else if let Some(paused) = row["paused_elapsed_seconds"].as_i64().filter(|n| *n >= 0) {
        Some((
            json!({"since":paused,"rgb":active,"paused":true}),
            epoch("last_activity_at"),
        ))
    } else if row["run_active"] == true && run > 0 {
        Some((
            json!({"since":run,"rgb":active,"running":true,"estimate_label":forecast()}),
            run,
        ))
    } else {
        let worked = epoch("last_worked_at");
        let mut since = worked.max(epoch("last_change_at"));
        if since <= 0 {
            since = epoch("last_activity_at");
        }
        // Unworked sessions must not appear older than the terminal itself.
        if worked <= 0 {
            since = since.max(run).max(epoch("session_started_at"));
        }
        let rgb = colors
            .categories
            .get(row["category"].as_str().unwrap_or_default())
            .unwrap_or(&colors.idle);
        (since > 0).then(|| (json!({"since":since,"rgb":rgb}), since))
    };
    eprintln!("selected={}", result.is_some());
    result
}

/// Rank duplicate terminal rows by active state, live session and clock instant.
/// Parameters: rows - normalized terminal fields; now - current epoch; colors - configured palette.
/// Returns: winning banner per outline id, preserving input order on ties.
fn banners(rows: &[Value], now: f64, colors: &Palette) -> Value {
    eprintln!("rows={} now={now} colors=<palette>", rows.len());
    let mut ranks = HashMap::new();
    let mut result = json!({});
    for row in rows {
        let tmux = row["tmux_name"].as_str().unwrap_or_default();
        let id = strip(
            row["note_id"]
                .as_str()
                .filter(|id| !id.is_empty())
                .unwrap_or(tmux),
        );
        if id.is_empty() {
            continue;
        }
        let Some((mut fields, since)) = banner(row, now, colors) else {
            continue;
        };
        let fixed = fields["paused"] == true || fields["waiting_reset"] == true;
        let rank = (
            fixed || fields["running"] == true,
            !strip(tmux).is_empty(),
            since,
        );
        if ranks.get(id).is_some_and(|previous| *previous >= rank) {
            continue;
        }
        for field in ["behind", "unpushed"] {
            if let Some(count) = row[format!("worktree_{field}")].as_i64().filter(|n| *n > 0) {
                fields[field] = json!(count);
            }
        }
        if !fixed
            && row["kind"] == "antigravity"
            && matches!(row["phase"].as_str(), Some("RUNNING" | "DONE" | "DRAFT"))
        {
            fields["antigravity_token"] = row["run_token"].clone();
            fields["native_start"] = row["task_started_at"].clone();
        }
        result[id] = fields;
        ranks.insert(id, rank);
    }
    eprintln!("banners={}", ranks.len());
    result
}

/// Dispatch a typed activity request to the same formatters used on the desktop.
/// Parameters: operation - requested rendering or banner selection.
/// Returns: native API response without events.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<activity>");
    let result = match operation {
        Operation::Time { mode, since, now } => json!(label::time_token(
            mode,
            since,
            now.as_f64().unwrap_or_default()
        )),
        Operation::Compact { seconds } => json!(label::compact(seconds)),
        Operation::Clock { seconds } => json!(label::clock(seconds)),
        Operation::Forecast { estimate } => json!(forecast_label(&estimate).unwrap_or_default()),
        Operation::Counts {
            token,
            unpushed,
            behind,
        } => json!(label::with_counts(token, unpushed, behind)),
        Operation::Banners { rows, now, colors } => {
            banners(&rows, now.as_f64().unwrap_or_default(), &colors)
        }
    };
    let reply = json!({"result":result,"events":[]});
    eprintln!("reply=<activity>");
    reply
}
