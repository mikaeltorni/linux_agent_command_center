//! Shared launcher option definitions, bound against the live parameter catalog.
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
pub(crate) struct Group {
    flags: String,
    #[serde(default)]
    commit: bool,
    include_no_skills: Option<bool>,
    #[serde(default)]
    include_persistent: bool,
    persistent: String,
    default: Option<String>,
    destination: String,
    tiers: Vec<(String, Vec<String>, String)>,
}

/// Describe goal switches and the optional per-launch skill bypass.
/// Parameters: commit - commit launcher; skills - expose the skill toggle.
/// Returns: ordered argparse definitions.
fn goals(commit: bool, skills: bool) -> Vec<Value> {
    eprintln!("commit={commit} skills={skills}");
    let suffix = if commit {
        " before applying the commit skill"
    } else {
        ""
    };
    let mut args = vec![json!({"group":{},"members":[
        {"parameter":"-g","action":"store_true","help":format!("prefix the prompt with /goal{suffix}")},
        {"parameter":"-ng","action":"store_true"}
    ]})];
    if skills {
        args.push(json!({"parameter":"-ns","action":"store_true"}));
    }
    eprintln!("{args:?}");
    args
}

/// Describe mutually exclusive effort aliases using the live catalog's resolved tiers.
/// Parameters: group - requested launcher flags and resolved model metadata.
/// Returns: argument group with optional default assignment.
fn effort(group: &Group) -> Vec<Value> {
    eprintln!("group=<launcher metadata>");
    let variant = group.flags == "opencode_variant";
    let mut members = Vec::new();
    if variant {
        let defaults: Vec<_> = ["-d", "-default", "--default"]
            .into_iter()
            .filter(|flag| {
                !group
                    .tiers
                    .iter()
                    .any(|(_, names, _)| names.iter().any(|name| name == flag))
            })
            .collect();
        if !defaults.is_empty() {
            members.push(
                json!({"names":defaults,"dest":group.destination,"action":"store_const",
                "const":"default","help":"use model's default OpenCode variant"}),
            );
        }
    }
    for (name, flags, resolved) in &group.tiers {
        let (dest, level, help) = if variant {
            (
                group.destination.as_str(),
                resolved,
                format!("use {resolved} OpenCode reasoning variant"),
            )
        } else {
            (
                "reasoning_effort",
                name,
                format!("use {name} reasoning effort"),
            )
        };
        members.push(
            json!({"names":flags,"dest":dest,"action":"store_const","const":level,"help":help}),
        );
    }
    if group.include_persistent {
        members.push(json!({"parameter":"-pers","action":"store_const","const":group.persistent}));
    }
    let mut result = vec![json!({"group":{},"members":members})];
    if !variant {
        result.push(json!({"defaults":{"reasoning_effort":group.default}}));
    }
    eprintln!("{result:?}");
    result
}

/// Expand a launcher flag group for the shared argument adapter.
/// Parameters: group - group name and live catalog fields.
/// Returns: ordered option descriptions for the parser.
pub(crate) fn answer(group: Group) -> Value {
    eprintln!("group=<launcher metadata>");
    let result = match group.flags.as_str() {
        "goal" => goals(group.commit, group.include_no_skills.unwrap_or(true)),
        "image" => vec![
            json!({"parameter":"--image","action":"append","type":"image","default":[]}),
            json!({"parameter":"-i","action":"store_true"}),
        ],
        "note" => vec![json!({"parameter":"-nn","action":"store_true"})],
        "prompt_extras" => vec![
            json!({"parameter":"-nm","action":"store_true","if_missing":true}),
            json!({"parameter":"-sg","default":"","if_missing":true}),
        ],
        "reasoning_effort" | "grok_reasoning" | "opencode_variant" => effort(&group),
        name => {
            let error = json!({"error":format!("unknown launcher flag group {name}")});
            eprintln!("{error}");
            return error;
        }
    };
    eprintln!("{result:?}");
    json!({"result":result,"events":[]})
}
