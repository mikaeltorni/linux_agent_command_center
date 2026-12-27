//! Account selection from verified quota readings, in registry order.

use serde::Deserialize;
use serde_json::{json, Number, Value};
mod route;
mod snapshot;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Launch {
        current: String,
        preferred: String,
        accounts: Vec<Account>,
        tolerance: i64,
    },
    Route(route::Route),
    Snapshot(snapshot::Check),
    Reserve {
        windows: Value,
        now: Number,
        incoming: bool,
    },
    Weekly {
        balances: Vec<(String, Number, i64)>,
    },
}

#[derive(Deserialize)]
pub struct Account {
    tag: String,
    reset: i64,
    blocked: bool,
    #[serde(default)]
    codex: bool,
    #[serde(default)]
    instance: i64,
    #[serde(default)]
    restricted: bool,
    #[serde(default)]
    windows: Value,
    #[serde(default)]
    protect: bool,
    #[serde(default)]
    previous_reset: i64,
    remembered: Option<i64>,
    balance: Option<Number>,
}

/// Compare two known deadlines within the preferred account's grace period.
/// Parameters: first and second - reset epochs, tolerance - inclusive gap in seconds.
/// Returns: whether both deadlines are known and close together.
fn nearby(first: i64, second: i64, tolerance: i64) -> bool {
    eprintln!("first={first} second={second} tolerance={tolerance}");
    let result = first != 0 && second != 0 && first.abs_diff(second) <= tolerance as u64;
    eprintln!("{result}");
    result
}

/// Choose a bare launch account, keeping the current one when appropriate.
/// Parameters: current - default tag, preferred - priority tag, accounts - verified accounts, tolerance - reset gap.
/// Returns: selected tag, or empty to keep the launch default.
fn launch(current: &str, preferred: &str, accounts: &[Account], tolerance: i64) -> String {
    eprintln!(
        "current=<redacted> preferred=<redacted> accounts={} tolerance={tolerance}",
        accounts.len()
    );
    let priority = accounts.iter().find(|a| a.tag == preferred);
    let mut available = accounts.iter().filter(|a| !a.blocked);
    let default = available.clone().find(|a| a.tag == current);
    let selected = if let Some(first) = available.next() {
        priority
            .filter(|a| !a.blocked && default.is_none_or(|d| nearby(a.reset, d.reset, tolerance)))
            .or(default)
            .or(Some(first))
    } else {
        let earliest = accounts
            .iter()
            .filter(|a| a.reset != 0)
            .min_by_key(|a| a.reset);
        priority
            .filter(|a| earliest.is_some_and(|e| nearby(a.reset, e.reset, tolerance)))
            .or(earliest)
    };
    let result = selected
        .filter(|a| a.tag != current)
        .map(|a| a.tag.clone())
        .unwrap_or_default();
    eprintln!("selected={}", !result.is_empty());
    result
}

/// Rank measured weekly balances, favoring the lower instance on a tie.
/// Parameters: balances - verified tag, remaining quota and account number.
/// Returns: best measured tag when available.
fn weekly<'a>(balances: impl Iterator<Item = (&'a str, &'a Number, i64)>) -> Option<&'a str> {
    eprintln!("balances=<redacted>");
    let result = balances
        .filter_map(|(tag, value, id)| Some((tag, value.as_f64()?, id)))
        .max_by(|a, b| a.1.total_cmp(&b.1).then(b.2.cmp(&a.2)).then(a.0.cmp(b.0)))
        .map(|a| a.0);
    eprintln!("selected={}", result.is_some());
    result
}

/// Resolve routing without opening or moving sessions.
/// Parameters: query - typed account readings and routing options.
/// Returns: reserve verdict, selected badge or absent destination.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<redacted routing data>");
    let result = match query {
        Query::Launch {
            current,
            preferred,
            accounts,
            tolerance,
        } => json!(launch(&current, &preferred, &accounts, tolerance)),
        Query::Route(route) => json!(route.resolve()),
        Query::Snapshot(check) => snapshot::evaluate(check),
        Query::Reserve {
            windows,
            now,
            incoming,
        } => json!(now
            .as_f64()
            .is_some_and(|epoch| route::low(&windows, epoch, incoming))),
        Query::Weekly { balances } => {
            json!(
                weekly(balances.iter().map(|(tag, n, id)| (tag.as_str(), n, *id)))
                    .unwrap_or_default()
            )
        }
    };
    eprintln!("result=<redacted routing decision>");
    result
}
