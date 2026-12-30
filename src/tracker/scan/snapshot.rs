//! Process snapshot operations for callers that supply their own classification hooks.
use crate::monitor_trace as eprintln;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::{BTreeMap, HashMap, HashSet};

type Parents = HashMap<i32, i32>;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Inventory,
    Ancestor {
        pid: i32,
        parents: Vec<(i32, i32)>,
        targets: HashSet<i32>,
    },
    Select {
        parents: Vec<(i32, i32)>,
        candidates: Vec<(i32, u64)>,
        tracked: HashSet<i32>,
    },
}

/// Read parent and start together for each command owned by this user.
/// Parameters: none.
/// Returns: process rows with the environment left unread.
fn inventory() -> Value {
    eprintln!("parameters=none");
    let commands = super::own_commands().into_iter().collect::<Vec<_>>();
    let rows = crate::runtime_history::collect_observations(&commands, |(pid, words)| {
        let (parent, ticks) = super::parent_and_start(*pid);
        Some(json!({"pid": pid, "ppid":parent, "start_ticks":ticks, "cmdline":words,"env":null}))
    });
    eprintln!("rows=<redacted processes>");
    Value::Array(rows)
}

/// Check the captured parent chain, stopping at cycles or missing parents.
/// Parameters: pid - child; parents - process snapshot; targets - possible ancestors; skip_self - ignore a loop back to the candidate.
/// Returns: whether a target occurs on this chain.
fn nested(pid: i32, parents: &Parents, targets: &HashSet<i32>, skip_self: bool) -> bool {
    eprintln!("pid={pid} parents=<snapshot> targets={targets:?} skip_self={skip_self}");
    let mut seen = HashSet::new();
    let mut child = pid;
    let mut result = false;
    while let Some(&parent) = parents.get(&child) {
        if parent == 0 || !seen.insert(parent) {
            break;
        }
        if (!skip_self || parent != pid) && targets.contains(&parent) {
            result = true;
            break;
        }
        child = parent;
    }
    eprintln!("{result}");
    result
}

/// Select outermost untracked processes in PID order, retaining the original start ticks.
/// Parameters: parents - snapshot links; candidates - classified PID and start ticks; tracked - existing tracker PIDs.
/// Returns: ordered PID and stable token pairs.
fn select(parents: Parents, candidates: Vec<(i32, u64)>, tracked: HashSet<i32>) -> Value {
    eprintln!("parents=<snapshot> candidates={candidates:?} tracked={tracked:?}");
    let candidates: BTreeMap<_, _> = candidates.into_iter().collect();
    let targets = candidates.keys().copied().collect();
    let result = json!(candidates
        .into_iter()
        .filter(|(pid, _)| !tracked.contains(pid) && !nested(*pid, &parents, &targets, true))
        .map(|(pid, ticks)| (pid, format!("scan-{pid}-{ticks}")))
        .collect::<Vec<_>>());
    eprintln!("result=<selected processes>");
    result
}

/// Route a typed snapshot request.
/// Parameters: query - process inventory or projected snapshot.
/// Returns: inventory, ancestry result or selected agents.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<snapshot>");
    let result = match query {
        Query::Inventory => inventory(),
        Query::Ancestor {
            pid,
            parents,
            targets,
        } => json!(nested(pid, &parents.into_iter().collect(), &targets, false)),
        Query::Select {
            parents,
            candidates,
            tracked,
        } => select(parents.into_iter().collect(), candidates, tracked),
    };
    eprintln!("result=<snapshot reply>");
    result
}
