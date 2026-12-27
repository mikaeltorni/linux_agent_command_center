//! Plan handoffs without reading the caller's environment or touching tmux.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

type Candidate = (String, String, String);

#[derive(Deserialize)]
#[serde(tag = "step", rename_all = "snake_case")]
pub enum Request {
    Batch {
        source: String,
        destination: String,
    },
    Environment {
        detach: bool,
        note: String,
        file: String,
        source: String,
        instance: String,
    },
    Receivers {
        known: BTreeSet<String>,
        source: String,
        destination: Option<String>,
        rows: Vec<Candidate>,
    },
    Recovery {
        registered: bool,
        launched: bool,
        health: Option<String>,
    },
}

/// Dispatch a typed transfer step.
/// Parameters: request - decoded launch or receiver facts.
/// Returns: launch arguments, environment patch, candidate indices or recovery action.
pub(super) fn answer(request: Request) -> Value {
    eprintln!("request=<redacted handoff>");
    let result = match request {
        Request::Batch {
            source,
            destination,
        } => json!([
            "agent-command-center",
            "transfer",
            "--source-session",
            source,
            "--harness",
            "ca",
            "--codex-instance",
            destination
        ]),
        Request::Environment {
            detach,
            note,
            file,
            source,
            instance,
        } => environment(detach, note, file, source, instance),
        Request::Receivers {
            known,
            source,
            destination,
            rows,
        } => receivers(known, source, destination, rows),
        Request::Recovery {
            registered,
            launched,
            health,
        } => recovery(registered, launched, health.as_deref()),
    };
    eprintln!("result=<redacted handoff>");
    result
}

/// Preserve inherited note fields unless detached or explicitly replaced.
/// Parameters: detach - clear inherited linkage; note - note ID; file - notes path; source - authorized tmux name; instance - requested account or empty.
/// Returns: environment updates with null for removals.
fn environment(
    detach: bool,
    note: String,
    file: String,
    source: String,
    instance: String,
) -> Value {
    eprintln!(
        "detach={detach} note=<redacted> file=<redacted> source=<redacted> instance={instance}"
    );
    let mut patch = BTreeMap::new();
    for (key, value, clear) in [
        (super::rows::NOTE_ID, note, detach),
        (super::rows::NOTES_FILE, file, detach),
        (super::rows::SOURCE_TMUX, source, true),
        (crate::codex_accounts::INSTANCE_ENV, instance, false),
    ] {
        if !value.is_empty() || clear {
            patch.insert(key, (!value.is_empty()).then_some(value));
        }
    }
    eprintln!("result=<redacted patch>");
    json!(patch)
}

/// Match new receivers in registry order before checking their terminals.
/// Parameters: known - preexisting IDs; source - authorized tmux name; destination - optional account; rows - ID, source and account triples.
/// Returns: matching indices in the original snapshot.
fn receivers(
    known: BTreeSet<String>,
    source: String,
    destination: Option<String>,
    rows: Vec<Candidate>,
) -> Value {
    eprintln!("known=<redacted> source=<redacted> destination={destination:?} rows=<redacted>");
    let result: Vec<_> = rows
        .into_iter()
        .enumerate()
        .filter_map(|(index, (id, origin, account))| {
            (!known.contains(&id)
                && origin == source
                && destination.as_ref().is_none_or(|d| d == &account))
            .then_some(index)
        })
        .collect();
    eprintln!("result={result:?}");
    json!(result)
}

/// Decide whether a wrapped launch requires a health probe or rollback.
/// Parameters: registered - receiver found; launched - launcher succeeded; health - probe result if available.
/// Returns: the next recovery action.
fn recovery(registered: bool, launched: bool, health: Option<&str>) -> Value {
    eprintln!("registered={registered} launched={launched} health={health:?}");
    let action = match (registered, launched, health) {
        (false, true, _) => "missing",
        (false, false, _) | (true, true, Some("ready")) => "finish",
        (true, true, None) => "probe",
        _ => "restore",
    };
    eprintln!("{action}");
    json!(action)
}
