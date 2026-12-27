//! Compact queue observations shared by the Local worker and terminal launcher.
use super::{queue, Object};
use serde::Deserialize;
use serde_json::{json, Value};

const STATUSES: [&str; 5] = ["queued", "running", "done", "failed", "cancelled"];

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Counts {
        #[serde(default)]
        line: bool,
        statuses: Vec<String>,
    },
    Running {
        statuses: Vec<String>,
        agents: Vec<(String, bool)>,
    },
    Slot {
        jobs: Vec<Job>,
        id: String,
        occupied: usize,
        limit: i64,
    },
    Finish {
        jobs: Vec<Job>,
        owners: Vec<String>,
        time: i64,
    },
    Busy {
        statuses: Vec<String>,
    },
    Idle {
        statuses: Vec<String>,
        since: bool,
    },
    Arguments {
        #[serde(default)]
        selectors: Vec<String>,
        resume: bool,
        all: bool,
        project: String,
        session: String,
        prompt: String,
    },
}

#[derive(Deserialize)]
pub struct Job {
    #[serde(default)]
    id: String,
    #[serde(default)]
    status: String,
    #[serde(default)]
    created_at: String,
    #[serde(default)]
    started_at: String,
}

/// Count each status once while retaining unexpected legacy status names.
/// Parameters: statuses - queue item statuses.
/// Returns: counters including zeros for all built-in states.
fn totals<'a>(statuses: impl Iterator<Item = &'a str>) -> Object {
    eprintln!("statuses=<queue>");
    let mut result = Object::from_iter(STATUSES.map(|name| (name.into(), json!(0))));
    for status in statuses {
        let value = result.entry(status).or_insert(json!(0));
        *value = json!(value.as_u64().unwrap_or_default() + 1);
    }
    eprintln!("result={result:?}");
    result
}

/// Format worker counters in the public command order.
/// Parameters: items - queue rows.
/// Returns: summary without unrecognized legacy statuses.
pub(super) fn display(items: &[Value]) -> String {
    eprintln!("items=<queue>");
    let counts = totals(items.iter().filter_map(|row| row["status"].as_str()));
    let result = summary(&counts);
    eprintln!("result={result}");
    result
}

/// Format known states in monitor order.
/// Parameters: counts - totals by status.
/// Returns: public queue summary.
fn summary(counts: &Object) -> String {
    eprintln!("counts={counts:?}");
    let result = STATUSES
        .map(|name| format!("{name} {}", counts[name]))
        .join(", ");
    eprintln!("result={result}");
    result
}

/// Count directly tracked and queued work without counting a registered job twice.
/// Parameters: statuses - queue states; agents - provider names and active flags.
/// Returns: occupied Local slots.
fn occupied(statuses: &[String], agents: &[(String, bool)]) -> usize {
    eprintln!("statuses=<queue> agents=<activity>");
    let queued = statuses.iter().filter(|s| *s == "running").count();
    let direct = agents
        .iter()
        .filter(|(kind, active)| kind == "qwen" && *active)
        .count();
    let result = queued.max(direct);
    eprintln!("result={result}");
    result
}

/// Find a waiting owner and reject withdrawn jobs before checking capacity.
/// Parameters: jobs - ordered queue; id - requested identifier.
/// Returns: index or terminal diagnostic.
fn waiting(jobs: &[Job], id: &str) -> Result<usize, &'static str> {
    eprintln!("jobs=<queue> id={id}");
    let result = match jobs.iter().position(|item| item.id == id) {
        None => Err("disappeared"),
        Some(i) if jobs[i].status == "cancelled" => Err("was cancelled"),
        Some(i) => Ok(i),
    };
    eprintln!("result={result:?}");
    result
}

/// Give precedence to strictly older requests, preserving equal-time concurrency.
/// Parameters: jobs - queue snapshot; id - waiting owner; used - consumed slots; limit - configured capacity.
/// Returns: index to start, null to wait, or a terminal error.
fn slot(jobs: &[Job], id: &str, used: usize, limit: i64) -> Value {
    eprintln!("jobs=<queue> id={id} used={used} limit={limit}");
    let result = match waiting(jobs, id) {
        Err(reason) => json!({"error":reason}),
        Ok(i)
            if (used as i128) < limit as i128
                && !jobs
                    .iter()
                    .any(|job| job.status == "queued" && job.created_at < jobs[i].created_at) =>
        {
            json!({"index":i})
        }
        _ => Value::Null,
    };
    eprintln!("result={result}");
    result
}

/// Preserve native resume scope and append the user prompt after all options.
/// Parameters: selectors - direct launch options; resume - resume request; all - all repositories; project - working directory; session - optional ID; prompt - prepared text.
/// Returns: trailing command arguments.
fn arguments(
    selectors: Vec<String>,
    resume: bool,
    all: bool,
    project: String,
    session: String,
    prompt: String,
) -> Vec<String> {
    eprintln!("selectors=<private> resume={resume} all={all} project={project} session=<private> prompt=<private>");
    let mut result = Vec::new();
    if resume {
        if !all {
            result.extend(["--cd".into(), project]);
        }
        result.extend(selectors);
        result.push("resume".into());
        if all {
            result.push("--all".into())
        }
        if !session.is_empty() {
            result.push(session)
        }
    }
    if !prompt.is_empty() {
        result.push(prompt)
    }
    eprintln!("result=<arguments>");
    result
}

/// Route typed observations and return only the decisions needed by the lock owner.
/// Parameters: operation - queue request without tracker state.
/// Returns: native API response.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<queue>");
    let result = match operation {
        Operation::Counts { statuses, line } => {
            let counts = totals(statuses.iter().map(String::as_str));
            if line { json!(summary(&counts)) } else { Value::Object(counts) }
        }
        Operation::Running { statuses, agents } => json!(occupied(&statuses, &agents)),
        Operation::Slot {
            jobs,
            id,
            occupied,
            limit,
        } => slot(&jobs, &id, occupied, limit),
        Operation::Finish { jobs, owners, time } => json!(jobs
            .iter()
            .enumerate()
            .filter_map(|(i, job)| {
                queue::ended_age(&job.id, &job.status, &job.started_at, &owners, time)
                    .map(|age| (i, age))
            })
            .collect::<Vec<_>>()),
        Operation::Busy { statuses } => json!(statuses.iter().any(|status| queue::busy(status))),
        Operation::Idle { statuses, since } => json!(queue::idle_change(
            statuses.iter().any(|status| queue::busy(status)),
            since
        )),
        Operation::Arguments {
            selectors,
            resume,
            all,
            project,
            session,
            prompt,
        } => json!(arguments(selectors, resume, all, project, session, prompt)),
    };
    eprintln!("result=<queue decision>");
    json!({"result":result,"events":[]})
}
