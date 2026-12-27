//! Monitor projections shared by native and embedded tracker commands.
use super::{flag, text, Object};
use crate::clock;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;

const STATUSES: [&str; 5] = ["queued", "running", "done", "failed", "cancelled"];

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Agents {
        agents: Vec<Object>,
        active: bool,
    },
    Summary {
        statuses: Vec<String>,
        line: bool,
    },
    Busy {
        statuses: Vec<String>,
    },
    Idle {
        statuses: Vec<String>,
        recorded: bool,
        timestamp: String,
    },
    Announcement {
        event: Event,
        fields: Object,
    },
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Event {
    Start,
    Finish,
}

impl Operation {
    /// Dispatch an already decoded display request.
    /// Parameters: self - private presentation inputs.
    /// Returns: bridge result and empty event list.
    pub fn answer(self) -> Value {
        eprintln!("self=<private>");
        let result = match self {
            Self::Agents { agents, active } => {
                let rows = agents.iter().collect::<Vec<_>>();
                json!(order(&rows, active))
            }
            Self::Summary { statuses, line } => summary(statuses.iter().map(String::as_str), line),
            Self::Busy { statuses } => json!(busy(statuses.iter().map(String::as_str))),
            Self::Idle {
                statuses,
                recorded,
                timestamp,
            } => idle(
                busy(statuses.iter().map(String::as_str)),
                recorded,
                timestamp,
            ),
            Self::Announcement { event, fields } => announcement(event, &fields),
        };
        eprintln!("result=<private>");
        json!({"result":result,"events":[]})
    }
}

/// Select stable positions so the caller can retain its original records.
/// Parameters: agents - rows in insertion order; active - restrict to active and recent turns.
/// Returns: row positions ordered by turn or session start.
pub(crate) fn order(agents: &[&Object], active: bool) -> Vec<usize> {
    eprintln!("agents=<private> active={active}");
    let current = clock::now_micros();
    let mut result: Vec<_> = (0..agents.len())
        .filter(|&i| {
            let agent = agents[i];
            !active
                || flag(agent, "active_turn")
                || clock::parse_iso(text(agent, "show_until"))
                    .is_some_and(|until| current - until < 3_000_000)
        })
        .collect();
    result.sort_by_key(|&i| {
        let turn = text(agents[i], "active_started_at");
        if active && !turn.is_empty() {
            turn
        } else {
            text(agents[i], "started_at")
        }
    });
    eprintln!("{result:?}");
    result
}

/// Count all statuses and render the standard ones in console order on request.
/// Parameters: statuses - queue labels; line - return console text instead of the full map.
/// Returns: counts or the console summary.
pub(super) fn summary<'a>(statuses: impl Iterator<Item = &'a str>, line: bool) -> Value {
    eprintln!("statuses=<private> line={line}");
    let mut totals: BTreeMap<_, usize> = STATUSES.map(|key| (key, 0)).into();
    for status in statuses {
        *totals.entry(status).or_default() += 1;
    }
    let result = if line {
        json!(STATUSES
            .map(|key| format!("{key} {}", totals[key]))
            .join(", "))
    } else {
        json!(totals)
    };
    eprintln!("{result}");
    result
}

/// Detect queued or running work without counting missing statuses.
/// Parameters: statuses - explicit queue labels.
/// Returns: whether work is pending.
pub(super) fn busy<'a>(mut statuses: impl Iterator<Item = &'a str>) -> bool {
    eprintln!("statuses=<private>");
    let result = statuses.any(|status| matches!(status, "queued" | "running"));
    eprintln!("{result}");
    result
}

/// Reset pending work or record the first idle instant.
/// Parameters: pending - queued or running work; recorded - idle time already present; timestamp - current time.
/// Returns: fields to update, empty for an unchanged idle queue.
pub(super) fn idle(pending: bool, recorded: bool, timestamp: String) -> Value {
    eprintln!("pending={pending} recorded={recorded} timestamp={timestamp}");
    let result = if !pending && recorded {
        json!({})
    } else {
        json!({"all_done_since":(!pending).then_some(timestamp),"all_done_announced":false})
    };
    eprintln!("{result}");
    result
}

/// Prepare the detached announcement without starting a process.
/// Parameters: event - lifecycle transition; fields - private runtime metadata.
/// Returns: command arguments, empty when no voice was selected.
fn announcement(event: Event, fields: &Object) -> Value {
    eprintln!("event=<lifecycle> fields=<private>");
    let mut args = Vec::new();
    if flag(fields, "voice") {
        let finish = matches!(event, Event::Finish);
        let name = if finish { "finish" } else { "start" };
        args.extend(["announce", "--event", name].map(str::to_owned));
        let mut keys = vec!["voice", "codex_home", "label", "project_name"];
        if finish {
            keys.extend(["project_path", "task_description", "completion_message"]);
        }
        keys.push("model_name");
        for key in keys {
            args.push(format!("--{}", key.replace('_', "-")));
            args.push(text(fields, key).to_owned());
        }
    }
    eprintln!("result=<private>");
    json!(args)
}
