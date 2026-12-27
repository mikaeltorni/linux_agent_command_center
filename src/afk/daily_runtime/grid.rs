//! Prepare twelve Sunday-first weeks for the dashboard's single canvas pass.
use super::{cell, clock};
use crate::afk::{presence::compact, presentation::blend_meter_tint};
use serde_json::{json, Value};

/// Read a nonnegative activity counter, retaining Python's boolean convention.
/// Parameters: value - untrusted day count.
/// Returns: truncated count or zero.
fn count(value: &Value) -> i64 {
    eprintln!("value=<counter>");
    let result = value
        .as_i64()
        .unwrap_or_else(|| value.as_f64().unwrap_or_default() as i64)
        .max(0)
        .max(i64::from(value == true));
    eprintln!("result={result}");
    result
}

/// Format a weekly heading using the ISO year containing Thursday.
/// Parameters: sunday - first day in epoch days; tokens - weekly total; seconds - positive measurements; estimated - any estimate; timed - runtime column enabled.
/// Returns: week, token count and optional runtime.
fn heading(sunday: i64, tokens: i64, seconds: f64, estimated: bool, timed: bool) -> String {
    eprintln!(
        "sunday={sunday} tokens={tokens} seconds={seconds} estimated={estimated} timed={timed}"
    );
    let thursday = sunday + 4;
    let year = clock::date(thursday);
    let jan = clock::days(&format!("{}-01-01", &year[..4])).expect("calendar year");
    let week = 1 + (thursday - jan) / 7;
    let usage = if tokens > 0 {
        compact(tokens)
    } else {
        "0K".to_string()
    };
    let mut result = format!("W{week:02}  {usage}");
    if timed {
        let runtime = if seconds > 0. {
            cell(seconds, estimated)
        } else {
            Value::Null
        };
        result.push_str("  ");
        result.push_str(runtime["label"].as_str().unwrap_or("0s"));
    }
    eprintln!("result={result}");
    result
}

/// Accept runtime text only with a six-digit RGB fill.
/// Parameters: run - published daily runtime.
/// Returns: safe text and fill or null.
fn runtime(run: &Value) -> Value {
    eprintln!("run=<runtime>");
    let color = run["color"].as_str().unwrap_or_default();
    let result = if run["label"].is_string()
        && color.len() == 7
        && color.starts_with('#')
        && color[1..].bytes().all(|b| b.is_ascii_hexdigit())
    {
        json!({"label":run["label"],"color":color})
    } else {
        Value::Null
    };
    eprintln!("result=<runtime label>");
    result
}

/// Format all opaque colors for one cell.
/// Parameters: rgb - commit shade; time - time tint; token - usage tint.
/// Returns: background and meter colors.
fn colors(rgb: [i64; 3], time: &[i64; 3], token: &[i64; 3]) -> [String; 3] {
    eprintln!("rgb={rgb:?} time={time:?} token={token:?}");
    let result = [
        rgb,
        blend_meter_tint(&rgb, time),
        blend_meter_tint(&rgb, token),
    ]
    .map(|[r, g, b]| format!("#{r:02x}{g:02x}{b:02x}"));
    eprintln!("result={result:?}");
    result
}

struct Grid {
    daily: Value,
    today: i64,
    peak: i64,
    time: [i64; 3],
    token: [i64; 3],
}

/// Build a cell with no interactive target for future dates.
/// Parameters: grid - calendar and palette; day - epoch day.
/// Returns: drawing data, tokens, seconds and estimate flag.
fn day_cell(grid: &Grid, day: i64) -> (Value, i64, f64, bool) {
    eprintln!("grid=<activity> day={day}");
    let key = clock::date(day);
    let daily = if day <= grid.today {
        &grid.daily
    } else {
        &Value::Null
    };
    let commits = count(&daily["commits"][&key]);
    let tokens = count(&daily["tokens"][&key]);
    let run = &daily["runtime"][&key];
    let seconds = run["seconds"]
        .as_f64()
        .filter(|v| v.is_finite() && *v > 0.)
        .unwrap_or_default();
    let fraction = commits as f64 / grid.peak as f64;
    let rgb = [
        (19. + 26. * fraction) as i64,
        (39. + 119. * fraction) as i64,
        (52. + 75. * fraction) as i64,
    ];
    let mut labels = Vec::new();
    if commits > 0 {
        labels.push(commits.to_string());
    }
    if tokens > 0 {
        labels.push(compact(tokens));
    }
    let stars = [
        ("minus_stars", "#ff6b6b", "activity-redstar"),
        ("stars", "#f6cf53", "activity-star"),
    ]
    .into_iter()
    .filter_map(|(name, color, tag)| {
        let n = count(&daily[name][&key]);
        (n > 0).then(|| (format!("★{n}"), color, tag))
    })
    .collect::<Vec<_>>();
    let data = json!({"key":(day<=grid.today).then_some(key),"colors":colors(rgb,&grid.time,&grid.token),
        "label":labels.join("  "),"runtime":runtime(run),"stars":stars});
    let result = (
        data,
        tokens,
        seconds,
        seconds > 0. && run["estimated"] == true,
    );
    eprintln!("result=<day cell>");
    result
}

/// Compute week totals and normalized meter heights from the same cells.
/// Parameters: daily - dashboard fields; today - local ISO date; time - time tint; token - usage tint.
/// Returns: twelve weeks in display order.
pub(super) fn build(daily: Value, today: String, time: [i64; 3], token: [i64; 3]) -> Value {
    eprintln!("daily=<calendar> today={today} time={time:?} token={token:?}");
    let epoch = clock::days(&today).unwrap_or_default();
    let sunday = epoch - (epoch + 4).rem_euclid(7);
    let timed = daily["runtime"].as_object().is_some_and(|v| !v.is_empty());
    let peak = daily["commits"]
        .as_object()
        .into_iter()
        .flat_map(|m| m.values())
        .map(count)
        .max()
        .unwrap_or(1)
        .max(1);
    let grid = Grid {
        daily,
        today: epoch,
        peak,
        time,
        token,
    };
    let mut weeks = Vec::new();
    let mut max_tokens = 1i64;
    let mut max_seconds = 0f64;
    for offset in 0..12 {
        let start = sunday - offset * 7;
        let mut tokens = 0i64;
        let mut seconds = 0.;
        let mut estimated = false;
        let mut cells = Vec::new();
        for index in 0..7 {
            let (data, n, s, guess) = day_cell(&grid, start + index);
            tokens = tokens.saturating_add(n);
            seconds += s;
            estimated |= guess;
            cells.push(data);
        }
        let date = clock::date(start);
        let stamp = format!(
            "{}.{}",
            date[8..].trim_start_matches('0'),
            date[5..7].trim_start_matches('0')
        );
        max_tokens = max_tokens.max(tokens);
        max_seconds = max_seconds.max(seconds);
        weeks.push((
            heading(start, tokens, seconds, estimated, timed),
            stamp,
            tokens,
            seconds,
            cells,
        ));
    }
    let result = Value::Array(
        weeks
            .into_iter()
            .map(|(label, date, tokens, seconds, cells)| {
                json!({
                    "label":label,"date":date,"tokens":tokens as f64/max_tokens as f64,
                    "time":if max_seconds>0.{seconds/max_seconds}else{0.},"cells":cells
                })
            })
            .collect(),
    );
    eprintln!("result=<weeks>");
    result
}
