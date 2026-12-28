//! Taskbar row and session presentation decisions. Keep opaque desktop records in Python.
mod publication;
use crate::{prompt_history::attachments::preview, pytext::strip, worktree};
use serde::Deserialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashSet};

type Prompts = (String, bool, String);

#[derive(Debug, Deserialize)]
pub struct Context {
    active: bool,
    known: bool,
    objective: String,
    vibe: Option<(bool, String)>,
    prompts: Prompts,
}

#[derive(Debug, Deserialize)]
pub struct Row {
    fields: Value,
    roots: Vec<String>,
    active_root: String,
    account: Option<serde_json::Number>,
    running: bool,
    run_active: Option<bool>,
    draft: bool,
    elapsed: Option<serde_json::Number>,
    capacity: bool,
    category: String,
    colors: BTreeMap<String, Value>,
    effort: String,
    #[serde(default)]
    active_subagents: Option<i64>,
}

#[derive(Debug, Deserialize)]
pub struct Tile {
    kind: String,
    phase: String,
    title: String,
    roots: Vec<String>,
}

#[derive(Debug, Deserialize)]
pub struct Groups {
    tiles: Vec<Tile>,
    order: BTreeMap<String, usize>,
    running: HashSet<String>,
    attention: HashSet<String>,
    instances: i64,
    observed: String,
}

#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Publication(publication::Publication),
    Visible {
        running: bool,
        capacity: bool,
        question: bool,
        reset: Option<i64>,
        now: i64,
    },
    Latest {
        prompts: Vec<String>,
    },
    Context(Context),
    Worktree {
        pane: String,
        project: String,
        resolved: String,
    },
    Row(Row),
    Groups(Groups),
}

/// Pick the last human instruction and the most recent explicit goal.
/// Parameters: prompts - session messages in chronological order.
/// Returns: bounded latest text, whether it is a goal and bounded goal text.
fn latest(prompts: Vec<String>) -> Prompts {
    eprintln!("prompts=<private>");
    let mut last = "";
    let mut goal = "";
    for item in prompts.iter().rev() {
        let text = strip(item);
        if text.is_empty()
            || [
                "<codex_internal_context",
                "<environment_context",
                "<INSTRUCTIONS>",
            ]
            .iter()
            .any(|prefix| text.starts_with(prefix))
        {
            continue;
        }
        if last.is_empty() {
            last = text;
        }
        if let Some(value) = text.strip_prefix("/goal ") {
            goal = value;
            break;
        }
    }
    let result = (
        preview(last, 240),
        last.starts_with("/goal "),
        preview(goal, 240),
    );
    eprintln!("result=<private previews>");
    result
}

/// Prefer live objectives and suppress completed goal prompts.
/// Parameters: context - provider observations and cached previews.
/// Returns: active goal flag and optional display text.
fn presentation(context: Context) -> Value {
    eprintln!("context=<private>");
    let Context {
        mut active,
        known,
        objective,
        vibe,
        prompts: (latest, is_goal, goal),
    } = context;
    let shown = if let Some((goal, prompt)) = vibe {
        let text = preview(&prompt, 240);
        active = goal || (text.is_empty() && active);
        (!text.is_empty()).then_some((if goal { "goal" } else { "prompt" }, text))
    } else if !strip(&objective).is_empty() {
        Some(("goal", preview(&objective, 240)))
    } else if active && !goal.is_empty() {
        Some(("goal", goal))
    } else if !latest.is_empty() && !(known && is_goal) {
        Some(("prompt", latest))
    } else {
        None
    };
    let result = json!({"goal_active":active,"session_context":shown.map(|(kind,text)|json!({"kind":kind,"text":text}))});
    eprintln!("result=<private context>");
    result
}

/// Select the transcript checkout unless it merely echoes the main project.
/// Parameters: pane - live directory; project - launch folder; resolved - transcript checkout.
/// Returns: preferred checkout when the pane is not already linked.
fn checkout(pane: String, project: String, resolved: String) -> String {
    eprintln!("pane=<private> project=<private> resolved=<private>");
    let result =
        if !resolved.is_empty() && (resolved != project || !worktree::root(&resolved).is_empty()) {
            resolved
        } else if !pane.is_empty() {
            pane
        } else {
            project
        };
    eprintln!("result=<private>");
    result
}

/// Retain only positive account numbers for Codex.
/// Parameters: kind - provider; account - parsed decimal instance.
/// Returns: account number or null.
fn instance(kind: &Value, account: Option<serde_json::Number>) -> Value {
    eprintln!("kind={kind} account=<private>");
    let result = json!(account.filter(|n| kind == "codex" && n.to_string() != "0"));
    eprintln!("result=<private>");
    result
}

/// Validate a paused task's integer duration.
/// Parameters: elapsed - integer time or absent when the source has another type.
/// Returns: elapsed seconds when nonnegative.
fn duration(elapsed: Option<serde_json::Number>) -> Option<serde_json::Number> {
    eprintln!("elapsed={elapsed:?}");
    let result = elapsed.filter(|n| !n.to_string().starts_with('-'));
    eprintln!("result={result:?}");
    result
}

/// Complete display fields using the lifecycle record and provider observations.
/// Parameters: row - JSON-safe display inputs, excluding private session metadata.
/// Returns: display row without opaque skill and estimate objects.
fn assemble(row: Row) -> Value {
    eprintln!("row=<private>");
    let mut fields = row.fields;
    let mut roots = row.roots;
    if !row.active_root.is_empty() && !roots.contains(&row.active_root) {
        roots.push(row.active_root);
    }
    roots.sort();
    fields["worktree_count"] = json!(roots.len());
    fields["worktrees"] = json!(roots);
    fields["codex_instance"] = instance(&fields["kind"], row.account);
    fields["run_active"] = json!(
        row.run_active
            .unwrap_or(row.running && fields["run_started_at"] != "")
    );
    fields["workflow"] = Value::Null;
    fields["has_draft"] = json!(row.draft || fields["phase"] == "DRAFT");
    if row.capacity {
        fields["model_at_capacity"] = json!(true);
        if let Some(elapsed) = duration(row.elapsed) {
            fields["paused_elapsed_seconds"] = json!(elapsed);
        }
    }
    if row.running {
        if let Some(count) = row.active_subagents.filter(|&n| n > 0) {
            fields["active_subagents"] = json!(count);
        }
    }
    if !row.effort.is_empty() {
        fields["reasoning_effort"] = json!(row.effort);
    }
    if let Some(color) = row.colors.get(&row.category) {
        fields["category"] = json!(row.category);
        fields["category_color"] = color.clone();
    }
    eprintln!("result=<private row>");
    fields
}

/// Order providers, sort rows stably, and count distinct worktrees within each provider.
/// Parameters: groups - projected row keys, configured phase sets and observation details.
/// Returns: payload skeleton with indices into the original display records.
fn group(groups: Groups) -> Value {
    eprintln!("groups=<private>");
    let mut buckets = BTreeMap::new();
    for (index, tile) in groups.tiles.iter().enumerate() {
        let rank = groups
            .order
            .get(&tile.kind)
            .copied()
            .unwrap_or(groups.order.len());
        buckets
            .entry((rank, &tile.kind))
            .or_insert_with(Vec::new)
            .push(index);
    }
    let mut providers = Vec::new();
    let mut total_running = 0;
    for ((_, kind), mut indices) in buckets {
        let tiles = &groups.tiles;
        let running = |idx: usize| groups.running.contains(&tiles[idx].phase);
        indices.sort_by_key(|&idx| (!running(idx), &tiles[idx].title));
        let active = indices.iter().filter(|&&idx| running(idx)).count();
        let attention = indices
            .iter()
            .filter(|&&idx| groups.attention.contains(&tiles[idx].phase))
            .count();
        let roots: HashSet<_> = indices.iter().flat_map(|&idx| &tiles[idx].roots).collect();
        providers.push(json!({"kind":kind,"live":indices.len(),"running":active,"attention":attention,"worktree_count":roots.len(),"agents":indices}));
        total_running += active;
    }
    let result = json!({"providers":providers,"updated_at":groups.observed,"lifecycle_observed_at":groups.observed,
        "codex_instance_count":groups.instances.max(1),"total_live":groups.tiles.len(),"total_running":total_running});
    eprintln!("result=<private provider groups>");
    result
}

/// Resolve display visibility at the lifecycle observation clock.
/// Parameters: running - in flight; capacity - paused; question - waiting on user; reset - queue reset time; now - observation time.
/// Returns: whether the monitor should request session context.
fn visible(running: bool, capacity: bool, question: bool, reset: Option<i64>, now: i64) -> bool {
    eprintln!(
        "running={running} capacity={capacity} question={question} reset={reset:?} now={now}"
    );
    let result = running || capacity || question || reset.is_some_and(|time| time > now);
    eprintln!("result={result}");
    result
}

/// Route typed taskbar requests.
/// Parameters: query - projected row, prompt or group fields.
/// Returns: resolved taskbar data.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<private>");
    let result = match query {
        Query::Publication(request) => publication::answer(request),
        Query::Visible {
            running,
            capacity,
            question,
            reset,
            now,
        } => json!(visible(running, capacity, question, reset, now)),
        Query::Latest { prompts } => json!(latest(prompts)),
        Query::Context(context) => presentation(context),
        Query::Worktree {
            pane,
            project,
            resolved,
        } => json!(checkout(pane, project, resolved)),
        Query::Row(row) => assemble(row),
        Query::Groups(groups) => group(groups),
    };
    eprintln!("result=<private>");
    result
}
