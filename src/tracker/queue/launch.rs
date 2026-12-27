//! Admission and command construction shared by immediate and waiting Local turns.
use super::{ended_age, Object};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Count {
        statuses: Vec<String>,
        agents: Vec<(String, bool)>,
    },
    Ended {
        jobs: Vec<(String, String, String)>,
        owners: Vec<String>,
        time: i64,
    },
    Admit {
        jobs: Vec<(String, String, String)>,
        target: Option<String>,
        running: i64,
        limit: i64,
    },
    Command {
        base: Vec<String>,
        selectors: Vec<String>,
        path: String,
        direct: bool,
        resume: bool,
        all: bool,
        session: Option<String>,
        prompt: String,
    },
    Environment {
        id: String,
        model: String,
        links: Vec<(String, String)>,
    },
    Item {
        fields: Object,
        resume: bool,
        seconds: i64,
        pid: i64,
        created: String,
    },
}

/// Check capacity and FIFO priority while retaining equal-time eligibility.
/// Parameters: jobs - id, status and creation time; target - optional queued id; running - active slots; limit - configured maximum.
/// Returns: launch decision and matching queue index or a terminal failure.
fn admission(
    jobs: &[(String, String, String)],
    target: Option<String>,
    running: i64,
    limit: i64,
) -> Value {
    eprintln!("jobs=<private> target=<private> running={running} limit={limit}");
    let result = match target {
        None => json!({"start":running < limit}),
        Some(id) => match jobs.iter().position(|row| row.0 == id) {
            None => json!({"failure":"disappeared"}),
            Some(i) if jobs[i].1 == "cancelled" => json!({"failure":"was cancelled"}),
            Some(i) => {
                let older = jobs
                    .iter()
                    .any(|row| row.1 == "queued" && row.2 < jobs[i].2);
                json!({"start":!older && running < limit,"index":i})
            }
        },
    };
    eprintln!("{result}");
    result
}

impl Operation {
    /// Resolve a Local queue projection without reading or writing tracker files.
    /// Parameters: self - typed operation and its private launch inputs.
    /// Returns: Python bridge reply containing the requested decision or fields.
    pub fn answer(self) -> Value {
        eprintln!("self=<private>");
        let result = match self {
            Self::Count { statuses, agents } => {
                let running = statuses.iter().filter(|s| *s == "running").count();
                let active = agents
                    .iter()
                    .filter(|(kind, on)| kind == "qwen" && *on)
                    .count();
                json!(running.max(active))
            }
            Self::Ended { jobs, owners, time } => json!(jobs
                .iter()
                .enumerate()
                .filter_map(|(i, (id, status, started))| ended_age(
                    status, id, started, &owners, time
                )
                .map(|age| (i, age)))
                .collect::<Vec<_>>()),
            Self::Admit {
                jobs,
                target,
                running,
                limit,
            } => admission(&jobs, target, running, limit),
            Self::Command {
                mut base,
                selectors,
                path,
                direct,
                resume,
                all,
                session,
                prompt,
            } => {
                if !direct {
                    base.extend_from_slice(&selectors);
                }
                if resume && !all {
                    base.extend(["--cd".into(), path]);
                }
                if direct {
                    base.extend(selectors);
                }
                if resume {
                    base.push("resume".into());
                    if all {
                        base.push("--all".into());
                    }
                    base.extend(session.filter(|s| !s.is_empty()));
                }
                if !prompt.is_empty() {
                    base.push(prompt);
                }
                json!(base)
            }
            Self::Environment { id, model, links } => environment(id, model, links),
            Self::Item {
                mut fields,
                resume,
                seconds,
                pid,
                created,
            } => {
                let prefix = if resume { "qr" } else { "qa" };
                fields.insert("id".into(), format!("{prefix}-{seconds}-{pid}").into());
                fields.insert("owner_pid".into(), pid.into());
                fields.insert("resume".into(), resume.into());
                fields.insert("created_at".into(), created.into());
                fields.insert("kind".into(), "qwen".into());
                fields.insert("status".into(), "queued".into());
                Value::Object(fields)
            }
        };
        eprintln!("result=<private>");
        json!({"result":result,"events":[]})
    }
}

/// Forward only populated model and automation fields to a waiting launcher.
/// Parameters: id - queue identity; model - selected local model; links - optional metadata pairs.
/// Returns: launch environment overrides.
fn environment(id: String, model: String, links: Vec<(String, String)>) -> Value {
    eprintln!("id=<private> model={model} links=<private>");
    let mut env = json!({"ACC_QUEUE_ID":id});
    if !model.is_empty() {
        env["ACC_LMSTUDIO_MODEL"] = json!(model);
    }
    for (key, value) in links {
        if !value.is_empty() {
            env[key] = json!(value);
        }
    }
    eprintln!("result=<private>");
    env
}
