//! Plan wrapped launches and transfer menus from non-secret provider facts.
use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;

type Account = (i64, String, bool, bool);
type Model = (String, String, String);
type Source = (String, String, String, bool);

#[derive(Deserialize)]
#[serde(tag = "command_action", rename_all = "snake_case")]
pub enum Command {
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
        selected: String,
    },
    Stopped {
        phases: Value,
        rows: Vec<Source>,
    },
}

/// Dispatch a typed session command.
/// Parameters: command - parsed launch or transfer request.
/// Returns: launch facts or ordered picker rows.
pub(super) fn run(command: Command) -> Value {
    eprintln!("command=<redacted>");
    let result = match command {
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
            selected,
        } => efforts(catalog, runtime, &selected),
        Command::Stopped { phases, rows } => stopped(&phases, rows),
    };
    eprintln!("result=<redacted command response>");
    result
}

/// Recognize only the wrapped standalone OpenCode goal form with an exact pane.
/// Parameters: kind - provider; pane - tmux pane ID; command - normalized launch arguments.
/// Returns: whether to watch for a stalled editor draft.
fn watch_goal(kind: &str, pane: &str, command: &[String]) -> bool {
    eprintln!("kind={kind} pane={pane} command=<redacted>");
    let result = kind == "opencode"
        && pane
            .strip_prefix('%')
            .is_some_and(|id| !id.is_empty() && id.bytes().all(|b| b.is_ascii_digit()))
        && command.len() == 7
        && command[1..4] == ["--standalone", "--auto", "--session"]
        && command[5] == "--prompt"
        && command[6].starts_with("/goal ");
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
            launcher && last == continuation,
            watch_goal(kind, pane, &command)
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
