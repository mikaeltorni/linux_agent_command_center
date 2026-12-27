//! Monitor projections shared by native and embedded tracker commands.
use super::{flag, text, Object};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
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
            Self::Announcement { event, fields } => announcement(event, &fields),
        };
        eprintln!("result=<private>");
        json!({"result":result,"events":[]})
    }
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
