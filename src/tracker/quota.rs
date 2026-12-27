//! Preserve one spoken alert per provider account until confirmed recovery.
use super::{speech, text, Object};
use serde::Deserialize;
use serde_json::{json, Number, Value};
use std::collections::BTreeSet;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Key {
        row: Object,
    },
    Message {
        row: Object,
        now: i64,
    },
    Clock {
        hour: i32,
        minute: i32,
    },
    Ledger {
        announcements: Object,
        imported: Object,
        combined: Object,
        updated: String,
    },
    Groups {
        rows: Vec<Object>,
        probe: String,
    },
    Recovery {
        rows: Vec<(String, String)>,
        previous: Value,
    },
    Episode {
        blocked: Vec<(String, Number, bool)>,
        previous: Value,
        known: bool,
        now: Number,
        stamp: String,
    },
}

/// Use the same account identity as the native completion hook.
/// Parameters: row - provider and optional account number.
/// Returns: persistent account key.
fn key(row: &Object) -> String {
    eprintln!("row=<identity>");
    let (kind, instance) = speech::limited_account(row);
    let result = format!("{kind}:{instance}");
    eprintln!("result=<account>");
    result
}

/// Collect distinct terminal names from an existing episode.
/// Parameters: previous - saved announcement or absent value.
/// Returns: sorted terminal names.
fn sessions(previous: &Value) -> BTreeSet<&str> {
    eprintln!("previous=<episode>");
    let result = previous["sessions"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect();
    eprintln!("result=<terminals>");
    result
}

/// Upgrade legacy terminal keys and import new combined alerts once per snapshot.
/// Parameters: announcements - saved episodes, imported - last imported timestamps,
/// combined - completion alerts, updated - publisher snapshot timestamp.
/// Returns: updated episode and import maps.
fn ledger(
    mut announcements: Object,
    mut imported: Object,
    combined: Object,
    updated: &str,
) -> Value {
    eprintln!("announcements=<episodes> imported=<timestamps> combined=<alerts> updated={updated}");
    for old in announcements.keys().cloned().collect::<Vec<_>>() {
        let mut fields = old.rsplitn(3, ':');
        if let (Some(instance), Some(kind), Some(session)) =
            (fields.next(), fields.next(), fields.next())
        {
            let account = key(&Object::from_iter([
                ("kind".into(), json!(kind)),
                ("codex_instance".into(), json!(instance)),
            ]));
            let timestamp = announcements.shift_remove(&old);
            let record = announcements
                .entry(account)
                .or_insert_with(|| json!({"announced_at":timestamp}));
            if record.is_object() {
                let mut names = sessions(record);
                names.insert(session);
                record["sessions"] = json!(names);
            }
        }
    }
    for (account, record) in combined {
        let stamp = record["announced_at"].as_str().unwrap_or_default();
        if imported.get(&account) != Some(&record["announced_at"]) && stamp <= updated {
            imported.insert(account.clone(), json!(stamp));
            let current = announcements
                .get(&account)
                .and_then(|v| v["announced_at"].as_str())
                .unwrap_or_default();
            if stamp >= current {
                announcements.insert(account, record);
            }
        }
    }
    eprintln!("result=<ledger>");
    json!([announcements, imported])
}

/// Preserve publisher order while excluding background probes.
/// Parameters: rows - projected sessions, probe - reserved terminal prefix.
/// Returns: ordered account groups of original indices.
fn groups(rows: &[Object], probe: &str) -> Object {
    eprintln!("rows=<sessions> probe={probe}");
    let mut result = Object::new();
    for (index, row) in rows.iter().enumerate() {
        let name = text(row, "tmux_name");
        if !name.is_empty() && !name.starts_with(probe) {
            if let Value::Array(indices) = result.entry(key(row)).or_insert_with(|| json!([])) {
                indices.push(json!(index));
            }
        }
    }
    eprintln!("result=<groups>");
    result
}

/// Require every previous blocker to be present in a healthy snapshot.
/// Parameters: rows - names and observed phases, previous - persisted episode.
/// Returns: whether live quota and pane checks may confirm recovery.
fn recovery(rows: &[(String, String)], previous: &Value) -> bool {
    eprintln!("rows=<sessions> previous=<episode>");
    let observed = rows.iter().map(|(name, _)| name.as_str()).collect();
    let result = !rows.is_empty()
        && sessions(previous).is_subset(&observed)
        && rows
            .iter()
            .all(|(_, phase)| matches!(phase.as_str(), "RUNNING" | "DONE"));
    eprintln!("result={result}");
    result
}

/// Keep peers suppressed until an expired deadline is followed by a new timed block.
/// Parameters: blocked - names, deadlines and mute flags, previous - prior episode,
/// known - whether a ledger entry exists, now - epoch seconds, stamp - local timestamp.
/// Returns: optional announcer index and the ledger record to retain after success.
fn episode(
    blocked: &[(String, Number, bool)],
    mut previous: Value,
    known: bool,
    now: &Number,
    stamp: &str,
) -> Value {
    eprintln!("blocked=<terminals> previous=<episode> known={known} now={now} stamp={stamp}");
    let at = now.as_f64().unwrap_or_default();
    let deadline = blocked.iter().map(|(_, n, _)| n).max_by(|a, b| {
        a.as_f64()
            .partial_cmp(&b.as_f64())
            .unwrap_or(std::cmp::Ordering::Equal)
    });
    let renewed = previous["reset_at"]
        .as_f64()
        .is_some_and(|last| last > 0.0 && last <= at)
        && deadline
            .and_then(Number::as_f64)
            .is_some_and(|end| end > at);
    let mut names: BTreeSet<_> = blocked.iter().map(|(name, _, _)| name.as_str()).collect();
    let result = if known && !renewed {
        if previous.is_object() {
            names.extend(sessions(&previous));
            previous["sessions"] = json!(names);
        }
        json!([null, previous])
    } else {
        let index = blocked.iter().position(|(_, _, muted)| !*muted);
        if index.is_some() {
            json!([index,{"sessions":names,"announced_at":stamp,"reset_at":deadline}])
        } else {
            json!([null, null])
        }
    };
    eprintln!("result=<episode>");
    result
}

/// Dispatch projected quota observations.
/// Parameters: operation - typed publisher or watcher request.
/// Returns: native API response with no additional log events.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<quota>");
    let result = match operation {
        Operation::Key { row } => json!(key(&row)),
        Operation::Message { row, now } => json!(speech::limit_text(&row, now, false)),
        Operation::Clock { hour, minute } => json!(speech::spoken_clock((hour, minute))),
        Operation::Ledger {
            announcements,
            imported,
            combined,
            updated,
        } => ledger(announcements, imported, combined, &updated),
        Operation::Groups { rows, probe } => Value::Object(groups(&rows, &probe)),
        Operation::Recovery { rows, previous } => json!(recovery(&rows, &previous)),
        Operation::Episode {
            blocked,
            previous,
            known,
            now,
            stamp,
        } => episode(&blocked, previous, known, &now, &stamp),
    };
    eprintln!("result=<quota decision>");
    json!({"result":result,"events":[]})
}
