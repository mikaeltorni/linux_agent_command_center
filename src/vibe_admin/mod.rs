//! Keeps the daily Vibe tokens of the Mistral web console.
//!
//! The console has no public API, so a dedicated Chrome profile reads it.
mod api;
mod browser;

use crate::token_usage::vibe::{saved_days, settings, STATE};
use crate::token_usage::Days;
use crate::{atomic_file, clock, tracker};
use serde::Serialize;
use std::io;
use std::path::Path;

/// Local days that one read covers.
pub const HISTORY_DAYS: i64 = 120;
const REFRESH_INTERVAL: f64 = 300.0;
const RETRY_INTERVAL: f64 = 900.0;

/// The saved totals. Fields are in the order of the state file.
#[derive(Clone, Serialize)]
pub struct State {
    pub daily: Days,
    pub fetched_day: Option<String>,
    pub updated_at: Option<String>,
    /// Epoch seconds of the last read, also when it failed.
    pub last_attempt_at: Option<f64>,
    pub login_required: bool,
    pub error: Option<String>,
}

/// Why the console could not be read.
pub enum Failure {
    /// Another login or read uses the profile.
    Busy(String),
    /// The user has to sign in.
    Login(String),
    Other(String),
}

/// Read the saved totals.
/// Parameters: folder - tracker state directory.
/// Returns: the totals; damaged entries are dropped.
pub fn load(folder: &Path) -> State {
    let saved = tracker::read_or_empty(&folder.join(STATE));
    let text = |name: &str| saved.get(name).and_then(|value| value.as_str()).map(String::from);
    State {
        daily: saved_days(&saved),
        fetched_day: text("fetched_day"),
        updated_at: text("updated_at"),
        last_attempt_at: saved.get("last_attempt_at").and_then(|value| value.as_f64()),
        login_required: saved.get("login_required").is_some_and(crate::token_usage::filled),
        error: text("error").filter(|error| !error.is_empty()),
    }
}

/// Read the console when the saved totals are old enough.
/// Parameters: folder - tracker state directory; force - ignore their age; days - local days to read.
/// Returns: the totals, or an error when they cannot be saved. A failed read keeps the old ones.
pub fn refresh(folder: &Path, force: bool, days: i64) -> io::Result<State> {
    let now = clock::now_micros() as f64 / 1e6;
    let mut state = load(folder);
    let interval = if state.error.is_some() { RETRY_INTERVAL } else { REFRESH_INTERVAL };
    if !force && state.last_attempt_at.is_some_and(|last| (0.0..interval).contains(&(now - last))) {
        return Ok(state);
    }
    let result = browser::fetch(&settings().0, days, now);
    if let Err(Failure::Busy(error)) = result {
        // The login that holds the profile writes the totals next.
        return Ok(State { error: Some(error), ..state });
    }
    state.last_attempt_at = Some(now);
    state.login_required = matches!(result, Err(Failure::Login(_)));
    match result {
        Ok(daily) => {
            state.daily.extend(daily);
            state.fetched_day = Some(clock::local_date(now));
            state.updated_at = Some(clock::iso_micros(clock::now_micros()));
            state.error = None;
        }
        Err(Failure::Busy(error) | Failure::Login(error) | Failure::Other(error)) => state.error = Some(error),
    }
    if state.login_required {
        eprintln!("Vibe needs a Mistral login. Run acc vibe-login.");
    }
    atomic_file::write(&folder.join(STATE), &serde_json::to_string(&state)?, 0o600)?;
    Ok(state)
}

/// Let the user sign in, then check the login with a read.
/// Parameters: folder - tracker state directory.
/// Returns: whether the read worked. Prints instructions and the result.
pub fn login(folder: &Path) -> bool {
    let (workspace, enabled) = settings();
    if !enabled {
        println!("Enable ACC_VIBE_ADMIN_USAGE and set a Mistral workspace before signing in.");
        return false;
    }
    let state = match browser::sign_in(&workspace).and_then(|()| refresh(folder, true, HISTORY_DAYS)) {
        Ok(state) => state,
        Err(error) => {
            println!("Vibe login failed: {error}");
            return false;
        }
    };
    if state.login_required {
        println!("Sign-in was not confirmed. Run acc vibe-login again.");
    }
    if let Some(error) = state.error {
        println!("Vibe refresh failed: {error}");
        return false;
    }
    let today = state.fetched_day.and_then(|day| state.daily.get(&day).copied()).unwrap_or(0);
    println!("Vibe usage refreshed. Tokens reported today: {}", grouped(today));
    true
}

/// Write a count with a comma between thousands.
/// Parameters: count - number that is not negative.
/// Returns: the text.
fn grouped(count: i64) -> String {
    let digits = count.to_string();
    let mut text = String::new();
    for (index, digit) in digits.chars().enumerate() {
        if index > 0 && (digits.len() - index) % 3 == 0 {
            text.push(',');
        }
        text.push(digit);
    }
    text
}

#[cfg(test)]
mod tests {
    /// Thousands are separated.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn groups_thousands() {
        for (count, text) in [(0, "0"), (321, "321"), (1_000, "1,000"), (12_345_678, "12,345,678")] {
            assert_eq!(super::grouped(count), text);
        }
    }
}
