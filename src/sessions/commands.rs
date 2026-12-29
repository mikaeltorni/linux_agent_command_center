//! Plan wrapped launches and transfer menus from provider facts and private selections.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};

type Account = (i64, String, bool, bool);
type Model = (String, String, String);
type Source = (String, String, String, bool);

type Receiver = (String, String, String);
type Availability = BTreeSet<(String, i64)>;
type Choice = (String, i64, bool);

#[derive(Deserialize)]
pub struct Selection {
    source_session: String,
    harness: String,
    prompt: String,
    codex_instance: Option<i64>,
    model: Option<String>,
    effort: Option<String>,
    images: Option<Vec<String>>,
}

/// Construct the same transfer command for both interactive pickers.
/// Parameters: selection - source, receiver overrides and private prompt inputs.
/// Returns: complete transfer namespace fields.
fn selection_args(selection: Selection) -> Value {
    eprintln!("selection=<private transfer>");
    let result = json!({
        "worktree":"", "prompt":selection.prompt, "source_session":selection.source_session,
        "session_id":"", "compact":false, "harness":selection.harness,
        "codex_instance":selection.codex_instance.unwrap_or_default(),
        "model":selection.model.unwrap_or_default(), "effort":selection.effort.unwrap_or_default(),
        "note_id":"", "notes_file":"", "note_text":"", "dry_run":false,
        "images":selection.images.unwrap_or_default()
    });
    eprintln!("result=<private transfer>");
    result
}

/// Select the initial transfer tier from the live provider defaults.
/// Parameters: harness - receiver command; defaults - configured runtime effort levels.
/// Returns: preferred level or an empty string for no preference.
fn preferred<'a>(harness: &str, defaults: &'a BTreeMap<String, String>) -> &'a str {
    eprintln!("harness={harness} defaults={defaults:?}");
    let result = match harness {
        "ca" => defaults.get("codex").map_or("medium", String::as_str),
        "ga" => defaults.get("grok").map_or("medium", String::as_str),
        "aa" | "cla" => "medium",
        "qa" | "cca" => "low",
        "oa" | "na" => "high",
        _ => "",
    };
    eprintln!("{result}");
    result
}

/// Match the shared catalog to registered transfer runtimes.
/// Parameters: catalog - titles and harness names; kinds - runtime names by harness.
/// Returns: supported receivers in catalog order.
fn receivers(catalog: Vec<(String, String)>, kinds: BTreeMap<String, String>) -> Value {
    eprintln!("catalog={catalog:?} kinds={kinds:?}");
    let rows: Vec<_> = catalog
        .into_iter()
        .filter_map(|(title, name)| {
            let kind = kinds.get(&name)?;
            Some((title, name, kind))
        })
        .collect();
    eprintln!("{rows:?}");
    json!(rows)
}

/// Validate a verified CLI instance against the focused source.
/// Parameters: source - focused runtime; kind - target runtime; account - required instance or any if absent; available - verified instances.
/// Returns: whether the receiver can be offered.
fn available_receiver(
    source: &str,
    kind: &str,
    account: Option<i64>,
    available: &Availability,
) -> bool {
    eprintln!("source={source} kind={kind} account={account:?} available={available:?}");
    let result = source != kind
        && available
            .iter()
            .any(|(runtime, id)| runtime == kind && account.is_none_or(|pin| pin == *id));
    eprintln!("{result}");
    result
}

/// Order focused destinations and request account discovery only when needed.
/// Parameters: source - focused runtime; receivers - supported harnesses; available - verified instances; accounts - eligible registered Codex choices when loaded.
/// Returns: destination labels, commands, runtime and optional account, or null to request accounts.
fn destinations(
    source: &str,
    receivers: Vec<Receiver>,
    available: Availability,
    accounts: Option<Vec<Choice>>,
) -> Value {
    eprintln!("source={source} receivers={receivers:?} available={available:?} accounts=<private>");
    let mut result = Vec::new();
    for (title, name, kind) in receivers {
        if kind == "codex" {
            if !available_receiver(source, &kind, None, &available) {
                continue;
            }
            let Some(rows) = &accounts else {
                eprintln!("null");
                return Value::Null;
            };
            for (label, id, _) in rows {
                if available_receiver(source, &kind, Some(*id), &available) {
                    result.push((label.clone(), name.clone(), kind.clone(), Some(*id)));
                }
            }
        } else if available_receiver(source, &kind, Some(1), &available) {
            result.push((title, name, kind, None));
        }
    }
    eprintln!("result=<private destinations>");
    json!(result)
}

#[derive(Deserialize)]
#[serde(tag = "command_action", rename_all = "snake_case")]
pub enum Command {
    Worktrees {
        sections: Vec<(String, String)>,
    },
    Probe {
        rows: Vec<(String, String)>,
        destination: String,
    },
    Receivers {
        catalog: Vec<(String, String)>,
        kinds: BTreeMap<String, String>,
    },
    Destinations {
        source: String,
        receivers: Vec<Receiver>,
        available: Availability,
        accounts: Option<Vec<Choice>>,
    },
    Selection {
        selection: Selection,
    },
    Launch {
        argv: Vec<String>,
        kind: String,
        pane: String,
        launcher: bool,
        continuation: String,
    },
    Accounts {
        rows: Vec<Account>,
        restricted: BTreeSet<i64>,
        logged_in_only: bool,
    },
    Models {
        specs: Vec<Model>,
        selected: String,
        configured: String,
    },
    Efforts {
        catalog: Vec<(String, String)>,
        runtime: Option<BTreeSet<String>>,
        harness: String,
        defaults: BTreeMap<String, String>,
    },
    Stopped {
        phases: Value,
        rows: Vec<Source>,
    },
}

/// Dispatch a typed session command.
/// Parameters: command - parsed launch or transfer request.
/// Returns: launch facts, display text, probe indices or ordered picker rows.
pub(super) fn run(command: Command) -> Value {
    eprintln!("command=<redacted>");
    let result = match command {
        Command::Worktrees { sections } => worktrees(sections),
        Command::Probe { rows, destination } => probes(rows, &destination),
        Command::Receivers { catalog, kinds } => receivers(catalog, kinds),
        Command::Destinations {
            source,
            receivers,
            available,
            accounts,
        } => destinations(&source, receivers, available, accounts),
        Command::Selection { selection } => selection_args(selection),
        Command::Launch {
            argv,
            kind,
            pane,
            launcher,
            continuation,
        } => launch(argv, &kind, &pane, launcher, &continuation),
        Command::Accounts {
            rows,
            restricted,
            logged_in_only,
        } => accounts(rows, restricted, logged_in_only),
        Command::Models {
            specs,
            selected,
            configured,
        } => models(specs, &selected, &configured),
        Command::Efforts {
            catalog,
            runtime,
            harness,
            defaults,
        } => efforts(catalog, runtime, preferred(&harness, &defaults)),
        Command::Stopped { phases, rows } => stopped(&phases, rows),
    };
    eprintln!("result=<redacted command response>");
    result
}

/// Decide whether session-exec should watch a stalled OpenCode startup draft.
/// Parameters: kind - provider; pane - tmux pane ID; command - normalized launch argv; continuation - boot recovery prompt.
/// Returns: whether OpenCode launched with a goal or boot continuation draft in a numeric tmux pane.
fn watch_goal(kind: &str, pane: &str, command: &[String], continuation: &str) -> bool {
    eprintln!("kind={kind} pane={pane} command=<redacted> continuation=<redacted>");
    let result = kind == "opencode"
        && pane
            .strip_prefix('%')
            .is_some_and(|id| !id.is_empty() && id.bytes().all(|b| b.is_ascii_digit()))
        && command.len() == 7
        && command[1..4] == ["--standalone", "--auto", "--session"]
        && command[5] == "--prompt"
        && (command[6].starts_with("/goal ")
            || (!continuation.is_empty() && command[6] == continuation));
    eprintln!("{result}");
    result
}

/// Remove CLI separators and classify startup callbacks.
/// Parameters: argv - trailing arguments; kind - provider; pane - tmux pane ID; launcher - provider records startup text late; continuation - boot recovery prompt.
/// Returns: normalized command and recovery and draft flags, or null for a missing command.
fn launch(argv: Vec<String>, kind: &str, pane: &str, launcher: bool, continuation: &str) -> Value {
    eprintln!(
        "argv=<redacted> kind={kind} pane={pane} launcher={launcher} continuation=<redacted>"
    );
    let command: Vec<_> = argv.into_iter().skip_while(|arg| arg == "--").collect();
    let result = match command.last() {
        None => Value::Null,
        Some(last) => json!([
            command,
            (launcher || matches!(kind, "opencode" | "antigravity"))
                && !continuation.is_empty()
                && last == continuation,
            watch_goal(kind, pane, &command, continuation)
        ]),
    };
    eprintln!("result=<redacted launch>");
    result
}

/// Label eligible accounts in registration order.
/// Parameters: rows - account IDs, labels, login and selection flags; restricted - blocked IDs; logged_in_only - require authentication.
/// Returns: display labels, numeric IDs and selected flags.
fn accounts(rows: Vec<Account>, restricted: BTreeSet<i64>, logged_in_only: bool) -> Value {
    eprintln!("rows=<redacted> restricted={restricted:?} logged_in_only={logged_in_only}");
    let result: Vec<_> = rows
        .into_iter()
        .filter(|(id, _, logged, _)| !restricted.contains(id) && (!logged_in_only || *logged))
        .map(|(id, label, logged, selected)| {
            let login = if logged { "logged in" } else { "not logged in" };
            (
                format!("CX{id} — {} — {login}", strip(&label)),
                id,
                selected,
            )
        })
        .collect();
    eprintln!("result=<redacted accounts>");
    json!(result)
}

/// Highlight the resolved model or prepend an unlisted configured default.
/// Parameters: specs - catalog labels, annotations and IDs; selected - resolved selection; configured - raw default.
/// Returns: labeled choices including the selected model.
fn models(specs: Vec<Model>, selected: &str, configured: &str) -> Value {
    eprintln!("specs={specs:?} selected={selected} configured={configured}");
    let mut result: Vec<_> = specs
        .into_iter()
        .map(|(label, note, id)| {
            let title = if note.is_empty() {
                label
            } else {
                format!("{label} — {note}")
            };
            let active = id == selected;
            (title, id, active)
        })
        .collect();
    if !result.iter().any(|row| row.2) {
        let title = if configured.is_empty() {
            "Provider default".to_owned()
        } else {
            format!("Configured — {configured}")
        };
        result.insert(0, (title, configured.to_owned(), true));
    }
    eprintln!("{result:?}");
    json!(result)
}

/// Retain catalog reasoning levels supported by the target runtime.
/// Parameters: catalog - title and level pairs; runtime - optional runtime restriction; selected - preferred level.
/// Returns: ordered choices with selected flags.
fn efforts(
    catalog: Vec<(String, String)>,
    runtime: Option<BTreeSet<String>>,
    selected: &str,
) -> Value {
    eprintln!("catalog={catalog:?} runtime={runtime:?} selected={selected}");
    let result: Vec<_> = catalog
        .into_iter()
        .filter(|(_, level)| {
            runtime
                .as_ref()
                .is_none_or(|allowed| allowed.contains(level))
        })
        .map(|(title, level)| {
            let active = level == selected;
            (title, level, active)
        })
        .collect();
    eprintln!("{result:?}");
    json!(result)
}

/// Validate a stopped secondary account against its published pane facts.
/// Parameters: phase - status publisher row; kind - registry provider; pin - saved account; transferred - already sent to a receiver.
/// Returns: whether the pane warrants a live tmux check.
fn eligible(phase: &Value, kind: &str, pin: &str, transferred: bool) -> bool {
    eprintln!("phase=<redacted> kind={kind} pin={pin} transferred={transferred}");
    let account = &phase["codex_instance"];
    let result = !transferred
        && kind == "codex"
        && phase["kind"] == kind
        && matches!(phase["phase"].as_str(), Some("STOPPED" | "RATE"))
        && pin.bytes().all(|b| b.is_ascii_digit())
        && pin.parse::<u64>().is_ok_and(|id| id >= 2)
        && (account == pin || (account.is_number() && account.to_string() == pin));
    eprintln!("{result}");
    result
}

/// Match registry rows to published panes without changing their order.
/// Parameters: phases - status by tmux name; rows - pane, provider, account and transfer flag.
/// Returns: source positions and trimmed pane names requiring a liveness check.
fn stopped(phases: &Value, rows: Vec<Source>) -> Value {
    eprintln!("phases=<redacted> rows=<redacted>");
    let mut result = Vec::new();
    for (index, (name, kind, pin, transferred)) in rows.into_iter().enumerate() {
        let pane = strip(&name);
        if !pane.is_empty() && eligible(&phases[pane], &kind, strip(&pin), transferred) {
            result.push((index, pane.to_owned()));
        }
    }
    eprintln!("{result:?}");
    json!(result)
}

/// Identify Codex windows requiring a live destination health check.
/// Parameters: rows - provider and account pairs; destination - selected account.
/// Returns: matching registry indices in source order.
fn probes(rows: Vec<(String, String)>, destination: &str) -> Value {
    eprintln!("rows=<private> destination=<private>");
    let result: Vec<_> = rows
        .into_iter()
        .enumerate()
        .filter_map(|(index, (kind, pin))| (kind == "codex" && pin == destination).then_some(index))
        .collect();
    eprintln!("{result:?}");
    json!(result)
}

/// Group nonempty linked worktree lists by their optional session headings.
/// Parameters: sections - headings and rendered worktree rows in registry order.
/// Returns: the assembled list or empty-state text.
fn worktrees(sections: Vec<(String, String)>) -> Value {
    eprintln!("sections=<private>");
    let blocks: Vec<_> = sections
        .into_iter()
        .filter_map(|(heading, body)| {
            if strip(&body).is_empty() {
                None
            } else if heading.is_empty() {
                Some(body)
            } else {
                Some(format!("{heading}\n{body}"))
            }
        })
        .collect();
    let text = if blocks.is_empty() {
        "No linked worktrees.".to_owned()
    } else {
        blocks.join("\n\n")
    };
    eprintln!("result=<private worktree list>");
    json!(text)
}
