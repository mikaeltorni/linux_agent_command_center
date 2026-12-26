//! Estimates how much of the daily free tier is left and publishes it.

use super::{open, WINDOW_SECONDS};
use crate::{atomic_file, clock, pyjson};
use rusqlite::{params, Connection, OptionalExtension, Result};
use serde_json::{json, Value};
use std::io;
use std::path::Path;
use std::time::Duration;

/// Daily requests of the free tier, as OpenCode published it until October 2026.
const DEFAULT_CAP: i64 = 200;
const PAID_ACTIVE_SECONDS: i64 = 6 * 3600;
const RESET_MEMORY_SECONDS: f64 = 7.0 * 24.0 * 3600.0;
pub(crate) const PAID: &str = "opencode-go";
const FREE_MODEL: &str = "json_extract(s.model,'$.providerID')='opencode' AND json_extract(s.model,'$.id') LIKE '%-free'";
const NO_ERROR: &str = "json_extract(sm.data,'$.error.type') IS NULL";
const REPLIES: &str = "FROM session_message sm JOIN session_v2 s ON s.id=sm.session_id WHERE sm.type='assistant'";

/// Successful free replies in one day.
struct Window {
    requests: i64,
    tokens: i64,
}

/// Read the configured daily limit.
///
/// Parameters: none.
/// Returns: OPENCODE_FREE_DAILY_REQUEST_CAP when it is a positive number, else 200.
pub fn daily_cap() -> i64 {
    let configured = std::env::var("OPENCODE_FREE_DAILY_REQUEST_CAP").unwrap_or_default();
    configured.trim().parse().ok().filter(|cap| *cap > 0).unwrap_or(DEFAULT_CAP)
}

/// Shorten a token count.
///
/// Parameters: amount - tokens.
/// Returns: text such as `950`, `14k` or `2.8M`.
fn short(amount: i64) -> String {
    if amount < 1000 {
        return amount.max(0).to_string();
    }
    let mut scaled = amount as f64 / 1000.0;
    let mut suffixes = ["k", "M", "B"].into_iter();
    let mut suffix = "T";
    for next in suffixes.by_ref() {
        if scaled < 1000.0 {
            suffix = next;
            break;
        }
        scaled /= 1000.0;
    }
    let number = format!("{scaled:.1}");
    format!("{}{suffix}", number.strip_suffix(".0").unwrap_or(&number))
}

/// Name a reset in the user's zone.
///
/// Parameters: seconds - epoch seconds.
/// Returns: weekday and time, such as `Sat 14:40`.
fn weekday_clock(seconds: f64) -> String {
    let day = clock::days(&clock::local_date(seconds)).unwrap_or_default();
    let name = ["Thu", "Fri", "Sat", "Sun", "Mon", "Tue", "Wed"][day.rem_euclid(7) as usize];
    let (hour, minute) = clock::local_clock(seconds);
    format!("{name} {hour:02}:{minute:02}")
}

/// Work out the next reset from the refusals OpenCode stored.
///
/// Parameters: database - open database; now - epoch seconds.
/// Returns: the next daily reset, or None without a recent refusal.
fn next_reset(database: &Connection, now: f64) -> Result<Option<f64>> {
    let latest: Option<f64> = database.query_row(
        "SELECT CAST(MAX(time_created + json_extract(data,'$.error.retryAfterMs')) AS REAL) FROM session_message \
         WHERE json_extract(data,'$.error.type')='provider.free-limit' AND time_created > ?1 \
         AND json_extract(data,'$.error.retryAfterMs') > 0 \
         AND json_type(data,'$.error.retryAfterMs') IN ('integer','real')",
        [((now - RESET_MEMORY_SECONDS) * 1000.0) as i64],
        |row| row.get(0),
    )?;
    Ok(latest.map(|latest| {
        let mut reset = latest / 1000.0;
        while reset <= now {
            reset += WINDOW_SECONDS as f64;
        }
        reset
    }))
}

/// Count the successful free replies of one day.
///
/// Parameters: database - open database; start, end - bounds in milliseconds.
/// Returns: the requests and their tokens.
fn window(database: &Connection, start: i64, end: i64) -> Result<Window> {
    let part = |name: &str| format!("COALESCE(json_extract(sm.data,'$.tokens.{name}'),0)");
    let query = format!(
        "SELECT COUNT(*), CAST(COALESCE(SUM({}+{}+{}),0) AS INTEGER) {REPLIES} AND {FREE_MODEL} \
         AND sm.time_created >= ?1 AND sm.time_created < ?2 AND {NO_ERROR}",
        part("input"), part("output"), part("reasoning"),
    );
    database.query_row(&query, [start, end], |row| Ok(Window { requests: row.get(0)?, tokens: row.get(1)? }))
}

/// List the free models of the sessions started in one day.
///
/// Parameters: database - open database; start, end - bounds in milliseconds.
/// Returns: sorted model names.
fn models(database: &Connection, start: i64, end: i64) -> Result<Vec<String>> {
    let query = format!(
        "SELECT DISTINCT json_extract(s.model,'$.id') FROM session_v2 s WHERE {FREE_MODEL} \
         AND s.time_created >= ?1 AND s.time_created < ?2 ORDER BY 1"
    );
    database.prepare(&query)?.query_map([start, end], |row| row.get(0))?.collect()
}

/// Tell whether the free tier was the last provider that worked. Idle days
/// keep it; only a later successful paid reply ends it.
///
/// Parameters: database - open database.
/// Returns: whether the free tier is in use.
fn free_is_current(database: &Connection) -> Result<bool> {
    let free: Option<i64> = database.query_row(
        &format!(
            "SELECT MAX(sm.time_created) {REPLIES} AND (({FREE_MODEL}) \
             OR json_extract(sm.data,'$.error.type')='provider.free-limit')"
        ),
        [],
        |row| row.get(0),
    )?;
    let paid: Option<i64> = database.query_row(
        &format!("SELECT MAX(sm.time_created) {REPLIES} AND json_extract(s.model,'$.providerID')=?1 AND {NO_ERROR}"),
        [PAID],
        |row| row.get(0),
    )?;
    Ok(free.is_some() && free > paid)
}

/// Estimate the free tier's use from OpenCode's database.
///
/// Parameters: path - database file; now - epoch seconds; cap - daily request limit.
/// Returns: the document to publish, or the database error.
pub fn reading(path: &Path, now: f64, cap: i64) -> Result<Value> {
    let database = open(path, Duration::from_millis(500))?;
    let (now_ms, day) = ((now * 1000.0) as i64, WINDOW_SECONDS * 1000);
    let paid_active = database
        .query_row(
            "SELECT 1 FROM session_v2 s WHERE json_extract(s.model,'$.providerID')=?1 AND s.time_created > ?2 LIMIT 1",
            params![PAID, now_ms - PAID_ACTIVE_SECONDS * 1000],
            |_| Ok(()),
        )
        .optional()?
        .is_some();
    let resets_at = next_reset(&database, now)?;
    let free_tier = !paid_active && free_is_current(&database)?;
    let end = resets_at.map_or(now_ms, |reset| (reset * 1000.0) as i64);
    let start = end - day;
    let today = window(&database, start, end)?;
    let yesterday = window(&database, start - day, start)?;
    let models = models(&database, start, end)?;
    let sample = if yesterday.requests > 0 { &yesterday } else { &today };
    let average = if sample.requests > 0 { sample.tokens as f64 / sample.requests as f64 } else { 0.0 };
    let left = ((cap - today.requests).max(0) as f64 * average).round_ties_even() as i64;
    let mut details = vec![
        "window: 24h daily (free tier) — the 5h rolling window belongs to paid OpenCode Go".to_string(),
        format!("requests: {}/{cap} used in the current window", today.requests),
        format!("tokens: {} this window, {} previous window", short(today.tokens), short(yesterday.tokens)),
        format!("~{} tokens left (estimated from the previous window)", short(left)),
    ];
    details.extend(resets_at.map(|reset| format!("resets at {}", weekday_clock(reset))));
    if !models.is_empty() {
        details.push(format!("models: {}", models.join(", ")));
    }
    Ok(json!({
        "source": "opencode_free_local",
        "checked_at": now,
        "free_tier": free_tier,
        "paid_go_active": paid_active,
        "window_kind": "daily-24h",
        "window_label": "24h",
        "requests_cap": cap,
        "requests_used": today.requests,
        "requests_yesterday": yesterday.requests,
        "used_percent": (today.requests as f64 / cap as f64 * 100.0).min(100.0),
        "tokens_today": today.tokens,
        "tokens_yesterday": yesterday.tokens,
        "tokens_left_estimate": left,
        "resets_at": resets_at.map(|reset| reset as i64),
        "models": models,
        "detail_lines": details,
    }))
}

/// Replace the published reading.
///
/// Parameters: path - file to replace; reading - new document.
/// Returns: nothing, or the file error.
pub fn publish(path: &Path, reading: &Value) -> io::Result<()> {
    atomic_file::write(path, &format!("{}\n", pyjson::dumps(reading, None, true)), 0o600)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Check the rounding and the suffixes.
    ///
    /// Parameters: none.
    /// Returns: nothing.
    #[test]
    fn shortens_token_counts() {
        let cases = [(0, "0"), (950, "950"), (14_000, "14k"), (738_289, "738.3k"), (2_800_000, "2.8M"), (3_000_000_000_000_000, "3000T")];
        for (amount, text) in cases {
            assert_eq!(short(amount), text);
        }
    }
}
