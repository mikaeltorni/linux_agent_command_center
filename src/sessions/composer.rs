//! Prepare a guarded continuation only for an empty, detached restored pane.
use crate::pytext::{split_lines, strip};
use regex::Regex;
use serde::Deserialize;
use serde_json::{json, Value};
use std::sync::LazyLock;

#[derive(Deserialize)]
pub struct Snapshot {
    output: String,
    first: Option<[String; 2]>,
    vibe: bool,
    prompt: String,
}

struct Pane<'a> {
    identity: [&'a str; 2],
    detached: bool,
    alternate: bool,
    screen: &'a str,
}

/// Decode tmux metadata separately from untrusted screen contents.
/// Parameters: output - display-message followed by capture-pane.
/// Returns: identity and terminal state when the metadata is well formed.
fn parse(output: &str) -> Option<Pane<'_>> {
    eprintln!("output=<redacted snapshot>");
    static META: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^(%[0-9]+) ([0-9]+) ([0-9]+) ([01])$").unwrap());
    let (meta, screen) = output.split_once('\n').unwrap_or((output, ""));
    let result = META.captures(meta).map(|captures| {
        let (_, [id, pid, attached, alternate]) = captures.extract();
        Pane {
            identity: [id, pid],
            detached: attached == "0",
            alternate: alternate == "1",
            screen,
        }
    });
    eprintln!("result=<redacted pane> parsed={}", result.is_some());
    result
}

/// Reject attached panes and changes of pane or process during polling.
/// Parameters: pane - parsed snapshot; first - identity observed at the first successful poll.
/// Returns: whether the original detached pane is still available.
fn retained(pane: &Pane, first: Option<&[String; 2]>) -> bool {
    eprintln!("pane=<redacted> first={first:?}");
    let result = pane.detached && first.is_none_or(|id| *id == pane.identity);
    eprintln!("{result}");
    result
}

/// Check the recent Cline placeholder or Vibe's last bordered editor.
/// Parameters: pane - parsed screen and terminal mode; vibe - whether to require Vibe's alternate screen.
/// Returns: whether the editor can accept a continuation.
fn empty(pane: &Pane, vibe: bool) -> bool {
    eprintln!("pane=<redacted> vibe={vibe}");
    let raw = split_lines(pane.screen);
    let lines: Vec<_> = raw.iter().rev().take(8).map(|s| strip(s)).collect();
    let result = if vibe {
        let mut borders = lines
            .iter()
            .enumerate()
            .filter_map(|(i, line)| line.starts_with('─').then_some(i));
        match (borders.next(), borders.next()) {
            (Some(bottom), Some(top)) if pane.alternate => {
                let editor = &lines[bottom + 1..top];
                editor.split_last().is_some_and(|(first, rest)| {
                    *first == ">" && rest.iter().all(|line| line.is_empty())
                })
            }
            _ => false,
        }
    } else {
        lines
            .iter()
            .any(|line| matches!(*line, "Ask anything..." | "Plan something..."))
    };
    eprintln!("{result}");
    result
}

/// Recheck pane ownership inside tmux immediately before sending literal text.
/// Parameters: identity - pane ID and PID; vibe - require alternate mode; prompt - literal continuation.
/// Returns: conditional tmux command vector.
fn guarded(identity: [&str; 2], vibe: bool, prompt: &str) -> Value {
    eprintln!("identity={identity:?} vibe={vibe} prompt=<redacted>");
    let [id, pid] = identity;
    let mut guard = concat!(
        "#{&&:#{==:#{session_attached},0},#{&&:#{==:#{pane_pid},PID},",
        "#{&&:#{==:#{pane_dead},0},#{==:#{pane_in_mode},0}}}}"
    )
    .replace("PID", pid);
    if vibe {
        guard = format!("#{{&&:{guard},#{{alternate_on}}}}");
    }
    let literal = super::pane::quote(prompt);
    let send = format!(
        "send-keys -t {id} -l {literal} ; send-keys -t {id} Enter ; display-message -p submitted"
    );
    let result = json!(["tmux", "if-shell", "-F", "-t", id, guard, send]);
    eprintln!("result=<redacted tmux argv>");
    result
}

/// Decide whether to stop polling, keep waiting or attempt guarded delivery.
/// Parameters: snapshot - captured output, first identity, editor kind and prompt.
/// Returns: null to stop, otherwise the stable identity and optional send command.
pub(super) fn plan(snapshot: Snapshot) -> Value {
    eprintln!("snapshot=<redacted>");
    let result = parse(&snapshot.output)
        .filter(|pane| retained(pane, snapshot.first.as_ref()))
        .map_or(Value::Null, |pane| {
            let command = empty(&pane, snapshot.vibe)
                .then(|| guarded(pane.identity, snapshot.vibe, &snapshot.prompt));
            json!([pane.identity, command])
        });
    eprintln!("result=<redacted delivery plan>");
    result
}
