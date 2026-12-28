//! Decisions for incremental updates to the shared taskbar document.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{HashMap, HashSet};

type Identity = [String; 3];
type Key = (Option<String>, Option<String>);
type Observation = (Key, bool, String);

#[derive(Debug, Deserialize)]
#[serde(tag = "operation", rename_all = "snake_case")]
pub enum Publication {
    Accounts {
        path: String,
    },
    Mute {
        flags: Vec<String>,
        directories: Vec<String>,
    },
    Rename {
        identity: Identity,
        rows: Vec<Identity>,
        category: String,
        colors: Value,
    },
    Question {
        phase: String,
        reason: String,
    },
    Updates {
        rows: Vec<(Key, String, String)>,
        updates: Vec<Observation>,
        running: HashSet<String>,
    },
    Owners {
        registry: Vec<String>,
        sessions: Vec<String>,
    },
    Counts {
        phases: Vec<Vec<String>>,
        running: HashSet<String>,
    },
}

/// Read only account identifiers from a potentially unavailable registry.
/// Parameters: path - registry filename.
/// Returns: decimal ID strings for conversion with Python's Unicode decimal tables.
fn accounts(path: String) -> Value {
    eprintln!("path={path}");
    let doc: Value = std::fs::read(path)
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default();
    let ids: Vec<_> = doc["instances"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|row| match &row["id"] {
            Value::String(id) => Some(id.clone()),
            Value::Number(n) if n.as_u64().is_some_and(|id| id > 0) => Some(n.to_string()),
            _ => None,
        })
        .collect();
    eprintln!("result=<private account candidates>");
    json!(ids)
}

/// Honor the first explicit setting, consulting files lazily after environment overrides.
/// Parameters: flags - canonical then legacy overrides; directories - state roots in preference order.
/// Returns: effective mute status.
fn muted(flags: Vec<String>, directories: Vec<String>) -> bool {
    eprintln!("flags=<private> directories={directories:?}");
    let files = directories
        .iter()
        .filter_map(|dir| std::fs::read_to_string(std::path::Path::new(dir).join("silent")).ok());
    let result = flags
        .into_iter()
        .chain(files)
        .find(|s| !strip(s).is_empty())
        .is_some_and(|s| {
            matches!(
                strip(&s).to_lowercase().as_str(),
                "1" | "true" | "yes" | "y" | "on" | "shutdown" | "poweroff"
            )
        });
    eprintln!("result={result}");
    result
}

/// Find every matching identity and resolve optional category fields.
/// Parameters: identity - session, pane and note IDs; rows - displayed IDs; category - requested label; colors - configured palette.
/// Returns: matching indices and category patch.
fn rename(identity: Identity, rows: Vec<Identity>, category: String, colors: Value) -> Value {
    eprintln!("identity=<private> rows=<private> category={category} colors={colors}");
    let indices: Vec<_> = rows
        .iter()
        .enumerate()
        .filter_map(|(i, row)| {
            identity
                .iter()
                .zip(row)
                .any(|(key, value)| !key.is_empty() && key == value)
                .then_some(i)
        })
        .collect();
    let name = strip(&category).to_lowercase();
    let color = &colors[&name];
    let fields = if crate::pytext::truthy(color) {
        json!({"category":name,"category_color":color})
    } else {
        json!({})
    };
    let result = json!([indices, fields]);
    eprintln!("result={result}");
    result
}

/// Recognize a picker waiting for user input.
/// Parameters: phase - displayed phase; reason - lifecycle reason.
/// Returns: whether the picker is waiting.
fn question(phase: &str, reason: &str) -> bool {
    eprintln!("phase={phase} reason={reason}");
    let result =
        strip(phase).eq_ignore_ascii_case("ATTN") && strip(reason) == "awaiting-user-answer";
    eprintln!("result={result}");
    result
}

/// Derive patches and running-count adjustments for changed picker states.
/// Parameters: rows - tile identities and phases; updates - ordered pane observations; running - active phases.
/// Returns: tile indices, field patches and count deltas.
fn patches(
    rows: Vec<(Key, String, String)>,
    updates: Vec<Observation>,
    running: HashSet<String>,
) -> Value {
    eprintln!("rows=<private> updates=<private> running={running:?}");
    let by_key: HashMap<_, _> = updates
        .into_iter()
        .map(|(key, wait, time)| (key, (wait, time)))
        .collect();
    let mut result = Vec::new();
    for (i, (key, phase, reason)) in rows.into_iter().enumerate() {
        let Some((waiting, time)) = by_key.get(&key) else {
            continue;
        };
        if *waiting == question(&phase, &reason) {
            continue;
        }
        let (next, why) = if *waiting {
            ("ATTN", "awaiting-user-answer")
        } else {
            ("RUNNING", "question-answered")
        };
        let delta = i32::from(!waiting) - i32::from(running.contains(&phase));
        result.push(json!([i,{"phase":next,"phase_reason":why,"run_active":!waiting,"question_observed_at":time},delta]));
    }
    eprintln!("result=<private observations>");
    Value::Array(result)
}

/// Resolve the last registered owner of each displayed session.
/// Parameters: registry - ordered registry IDs; sessions - display IDs.
/// Returns: matched tile and owner indices.
fn owners(registry: Vec<String>, sessions: Vec<String>) -> Value {
    eprintln!("registry=<private> sessions=<private>");
    let lookup: HashMap<_, _> = registry
        .into_iter()
        .enumerate()
        .filter(|(_, id)| !id.is_empty())
        .map(|(i, id)| (id, i))
        .collect();
    let result: Vec<_> = sessions
        .iter()
        .enumerate()
        .filter_map(|(i, id)| lookup.get(id).map(|owner| (i, *owner)))
        .collect();
    eprintln!("result={result:?}");
    json!(result)
}

/// Count running tiles after the workflow refresh.
/// Parameters: phases - provider phase groups; running - active phases.
/// Returns: per-provider counts and their sum.
fn counts(phases: Vec<Vec<String>>, running: HashSet<String>) -> Value {
    eprintln!("phases={phases:?} running={running:?}");
    let counts: Vec<_> = phases
        .iter()
        .map(|group| {
            group
                .iter()
                .filter(|phase| running.contains(*phase))
                .count()
        })
        .collect();
    let result = json!([counts, counts.iter().sum::<usize>()]);
    eprintln!("result={result}");
    result
}

/// Route decoded publication requests.
/// Parameters: request - typed publication arguments.
/// Returns: projected observations or update instructions.
pub fn answer(request: Publication) -> Value {
    eprintln!("request=<private>");
    let result = match request {
        Publication::Accounts { path } => accounts(path),
        Publication::Mute { flags, directories } => json!(muted(flags, directories)),
        Publication::Rename {
            identity,
            rows,
            category,
            colors,
        } => rename(identity, rows, category, colors),
        Publication::Question { phase, reason } => json!(question(&phase, &reason)),
        Publication::Updates {
            rows,
            updates,
            running,
        } => patches(rows, updates, running),
        Publication::Owners { registry, sessions } => owners(registry, sessions),
        Publication::Counts { phases, running } => counts(phases, running),
    };
    eprintln!("result=<private>");
    result
}
