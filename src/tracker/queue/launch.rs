//! Metadata construction shared by immediate and waiting Local turns.
use super::Object;
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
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

impl Operation {
    /// Resolve a Local queue projection without reading or writing tracker files.
    /// Parameters: self - typed operation and its private launch inputs.
    /// Returns: Python bridge reply containing the requested decision or fields.
    pub fn answer(self) -> Value {
        eprintln!("self=<private>");
        let result = match self {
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
