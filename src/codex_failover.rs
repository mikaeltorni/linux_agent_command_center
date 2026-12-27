//! Account selection from verified quota readings, in registry order.

use serde::Deserialize;
use serde_json::Number;

#[derive(Deserialize, Debug)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Launch {
        current: String,
        preferred: String,
        accounts: Vec<Account>,
        tolerance: i64,
    },
    Priority {
        preferred: String,
        destination: String,
        blocked: bool,
        reset: i64,
        other: i64,
        remembered: Option<i64>,
        now: Number,
        tolerance: i64,
    },
    Earlier {
        scheduled: String,
        rotate: bool,
        accounts: Vec<Account>,
        now: Number,
        deadline: Number,
    },
    Weekly {
        balances: Vec<(String, Number, i64)>,
    },
}

#[derive(Deserialize, Debug)]
pub struct Account {
    tag: String,
    reset: i64,
    blocked: bool,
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

/// Resolve the requested routing policy without opening or moving sessions.
/// Parameters: query - typed account readings and routing options.
/// Returns: selected badge or an empty string when no move should be made.
pub fn answer(query: Query) -> String {
    eprintln!("query=<redacted routing data>");
    let result = match query {
        Query::Launch {
            current,
            preferred,
            accounts,
            tolerance,
        } => launch(&current, &preferred, &accounts, tolerance),
        Query::Priority {
            preferred,
            destination,
            blocked,
            reset,
            other,
            remembered,
            now,
            tolerance,
        } => {
            let now = now.as_f64().unwrap();
            let near = nearby(reset, other, tolerance);
            if !blocked && near {
                preferred
            } else if blocked
                && reset as f64 > now
                && ((near && other as f64 <= now) || remembered == Some(reset))
            {
                String::new()
            } else {
                destination
            }
        }
        Query::Earlier {
            scheduled,
            rotate,
            accounts,
            now,
            deadline,
        } => accounts
            .into_iter()
            .filter(|a| {
                a.blocked
                    && (rotate || a.tag == scheduled)
                    && now.as_f64().unwrap() < a.reset as f64
                    && (a.reset as f64) < deadline.as_f64().unwrap()
            })
            .min_by_key(|a| (a.reset, a.tag != scheduled))
            .map(|a| a.tag)
            .unwrap_or_default(),
        Query::Weekly { balances } => balances
            .into_iter()
            .max_by(|a, b| {
                a.1.as_f64()
                    .partial_cmp(&b.1.as_f64())
                    .unwrap()
                    .then(b.2.cmp(&a.2))
                    .then(a.0.cmp(&b.0))
            })
            .map(|a| a.0)
            .unwrap_or_default(),
    };
    eprintln!("selected={}", !result.is_empty());
    result
}
