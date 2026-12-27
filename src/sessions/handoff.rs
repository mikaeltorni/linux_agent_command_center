//! Plan handoffs without reading the caller's environment or touching tmux.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

type Candidate = (String, String, String);

#[derive(Deserialize)]
#[serde(tag = "step", rename_all = "snake_case")]
pub enum Request {
    Batch {
        sources: Vec<String>,
        current: Vec<(String, String)>,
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
    Identity,
    Inputs(Inputs),
    Instance {
        kind: String,
    },
    Recovery(Outcome),
}

/// Dispatch a typed transfer step.
/// Parameters: request - decoded launch or receiver facts.
/// Returns: launch arguments, input defaults, account refusal, environment changes, candidates or recovery action.
pub(super) fn answer(request: Request) -> Value {
    eprintln!("request=<redacted handoff>");
    let result = match request {
        Request::Batch {
            sources,
            current,
            destination,
        } => batch(sources, current, &destination),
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
        Request::Identity => json!([
            "ACC_RUN_ID",
            "ACC_SKIP_TRACKER",
            "ATTS_SUPPRESS_ANNOUNCEMENTS",
            "ACC_RAW_LAUNCH",
            "ACC_MODEL_NAME",
            "ACC_LABEL",
            "ACC_PROJECT_PATH",
            "ACC_AGENT_PROJECT_NAME",
            "ACC_INSTANCE"
        ]),
        Request::Inputs(fields) => inputs(fields),
        Request::Instance { kind } => instance_refusal(&kind),
        Request::Recovery(outcome) => recovery(outcome),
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
        "detach={detach} note=<redacted> file=<redacted> source=<redacted> instance=<redacted>"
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
    eprintln!("known=<redacted> source=<redacted> destination=<redacted> rows=<redacted>");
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

#[derive(Deserialize)]
pub struct Inputs {
    explicit: BTreeMap<String, String>,
    directory: String,
    pane: String,
    inherited: (String, String),
    bridge: Option<bool>,
    compact: bool,
    dry_run: bool,
    copy_only: bool,
}

/// Resolve explicit command fields before inheriting the source window and notes.
/// Parameters: fields - selected transfer arguments, source metadata and optional bridge availability.
/// Returns: plan arguments and detachment flag or null when the bridge needs checking.
fn inputs(fields: Inputs) -> Value {
    eprintln!("fields=<private transfer>");
    let mut args = fields.explicit;
    let (note, file) = fields.inherited;
    let inherited_only = (!note.is_empty() || !file.is_empty())
        && !args.contains_key("note_id")
        && !args.contains_key("notes_file");
    if inherited_only && fields.bridge.is_none() {
        eprintln!("null");
        return Value::Null;
    }
    let detach = inherited_only && fields.bridge == Some(false);
    if !detach {
        args.entry("note_id".into()).or_insert(note);
        args.entry("notes_file".into()).or_insert(file);
    }
    args.entry("session_id".into()).or_insert(fields.pane);
    let mut plan = json!({
        "worktree":args.remove("worktree").unwrap_or(fields.directory),
        "prompt":args.remove("prompt").unwrap_or_default(),
        "note_text":args.remove("note_text").unwrap_or_default(),
        "compact":fields.compact, "dry_run":fields.dry_run, "close_source":!fields.copy_only,
    });
    for key in [
        "session_id",
        "note_id",
        "notes_file",
        "harness",
        "model",
        "effort",
    ] {
        plan[key] = json!(args.remove(key).filter(|v| !v.is_empty()));
    }
    eprintln!("result=<private transfer plan>");
    json!([plan, detach])
}

/// Reject a pinned account for a runtime that cannot use it.
/// Parameters: kind - selected runtime.
/// Returns: rejection message or null for a Codex receiver.
fn instance_refusal(kind: &str) -> Value {
    eprintln!("kind={kind}");
    let result = json!((kind != "codex").then_some("--codex-instance requires the ca harness"));
    eprintln!("{result}");
    result
}

#[derive(Deserialize)]
pub struct Outcome {
    status: i64,
    wrapped_source: bool,
    registered: Option<bool>,
    health: Option<String>,
    linked: bool,
    marked: Option<bool>,
    kind: String,
    pinned: bool,
}

/// Check receiver availability before updating any linked note.
/// Parameters: outcome - launch status, receiver registration and health.
/// Returns: next observation or failure, restoration flag, exit status and user-facing error.
fn receiver_check(outcome: &Outcome) -> Option<Value> {
    eprintln!("outcome=<private launch>");
    let result = match (
        outcome.wrapped_source,
        outcome.registered,
        outcome.status,
        outcome.health.as_deref(),
    ) {
        (false, _, _, _) => None,
        (true, None, _, _) => Some(json!(["lookup", false, null, null])),
        (true, Some(false), 0, _) => Some(json!([
            "missing",
            false,
            1,
            "receiving session was not registered."
        ])),
        (true, Some(true), 0, None) => Some(json!(["probe", false, null, null])),
        (true, Some(true), 0, Some("ready")) => None,
        (true, Some(true), 0, Some(reason)) => Some(json!([
            "unusable",
            true,
            1,
            format!(
                "receiving session is {}; source remains available.",
                reason.replace('_', " ")
            )
        ])),
        (true, Some(registered), status, _) => Some(json!(["finish", registered, status, null])),
    };
    eprintln!("result=<receiver decision>");
    result
}

/// Finalize a transfer only after successful receiver verification and any note update.
/// Parameters: outcome - current launch, receiver and note observations.
/// Returns: requested operation, rollback flag, final status and optional message.
fn recovery(outcome: Outcome) -> Value {
    eprintln!("outcome=<private transfer>");
    let result = if let Some(check) = receiver_check(&outcome) {
        check
    } else if outcome.status != 0 || !outcome.linked || outcome.marked == Some(true) {
        json!(["finish", false, outcome.status, null])
    } else if outcome.marked == Some(false) {
        json!([
            "retarget_failed",
            outcome.registered == Some(true),
            1,
            "linked note could not be retargeted; source remains available."
        ])
    } else if outcome.kind == "codex" && !outcome.pinned {
        json!(["selected_account", false, null, null])
    } else {
        json!(["retarget", false, null, null])
    };
    eprintln!("result=<transfer decision>");
    result
}

/// Recheck that a selected source remains stopped on a different account.
/// Parameters: source - selected ID; current - latest stopped IDs outside the destination.
/// Returns: whether the original selection can still launch.
fn still_eligible(source: &str, current: &BTreeSet<String>) -> bool {
    eprintln!("source=<private> current=<private>");
    let id = crate::pytext::strip(source);
    let result = !id.is_empty() && current.contains(id);
    eprintln!("{result}");
    result
}

/// Plan one child per still eligible source in the original picker order.
/// Parameters: sources - initial source IDs; current - fresh ID and account pairs; destination - chosen account.
/// Returns: transfer arguments or null for each skipped source.
fn batch(sources: Vec<String>, current: Vec<(String, String)>, destination: &str) -> Value {
    eprintln!("sources=<private> current=<private> destination=<private>");
    let available = current
        .into_iter()
        .filter_map(|(id, account)| (account != destination).then_some(id))
        .collect();
    let result: Vec<_> = sources
        .into_iter()
        .map(|source| {
            still_eligible(&source, &available).then(|| {
                json!([
                    "agent-command-center",
                    "transfer",
                    "--source-session",
                    source,
                    "--harness",
                    "ca",
                    "--codex-instance",
                    destination
                ])
            })
        })
        .collect();
    eprintln!("result=<private transfer arguments>");
    json!(result)
}
