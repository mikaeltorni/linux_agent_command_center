//! Decisions made after the tracker parses a provider command.
mod frontend;
use crate::pytext::{is_space, strip};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub(crate) enum Operation {
    Route(frontend::Entry),
    Plan(frontend::Launch),
    PinGoal {
        prompt: String,
        resume: bool,
    },
    Mention {
        path: String,
    },
    Images {
        kind: String,
        native: bool,
        paths: Vec<String>,
        header: String,
        initial: String,
    },
    Vibe {
        prompt: String,
    },
    Prompt {
        prompt: String,
        recursive: bool,
        repository: Option<String>,
        research: Option<String>,
    },
    Antigravity {
        model: Option<String>,
        effort: Option<String>,
        catalog: Vec<(String, String, Vec<String>)>,
    },
    Options {
        kind: String,
        model: Option<String>,
        commit: bool,
        resume: bool,
    },
    Picker {
        command: Vec<String>,
        selectors: Vec<String>,
    },
    Github {
        remote: String,
    },
    Visibility {
        slug: String,
        payload: Value,
    },
    Session {
        project: String,
        spec: String,
    },
}

/// Translate an explicit ACC goal for Vibe's interactive input.
/// Parameters: prompt - prepared launch text.
/// Returns: Vibe text with unrelated slash commands preserved.
fn vibe(prompt: String) -> String {
    eprintln!("prompt=<private>");
    let result = if prompt == "/goal" || prompt.starts_with("/goal ") {
        format!("Goal: {}", prompt[5..].trim_start_matches(is_space))
    } else {
        prompt
    };
    eprintln!("result=<private prompt>");
    result
}

/// Add Claude recursion before the shared research appendix.
/// Parameters: prompt - goal-adjusted text; recursive - Claude loop mode; repository - requested target; research - fetched results.
/// Returns: prepared provider text.
fn compose(
    mut prompt: String,
    recursive: bool,
    repository: Option<String>,
    research: Option<String>,
) -> String {
    eprintln!("prompt=<private> recursive={recursive} repository=<private> research=<private>");
    if recursive {
        prompt.insert_str(0, "/loop ");
    }
    if let Some(text) = research.filter(|s| !s.is_empty()) {
        let target = repository
            .as_deref()
            .filter(|s| !s.is_empty())
            .unwrap_or("the default repository");
        prompt.push_str(&format!("\n\nSearch results for `{target}`:\n{text}\n"));
    }
    eprintln!("result=<private prompt>");
    prompt
}

/// Reject a tier unsupported by the matched native model.
/// Parameters: label - display name; tiers - available levels; effort - requested level.
/// Returns: refusal text when the level is unsupported.
fn refusal(label: &str, tiers: &[String], effort: &str) -> Option<String> {
    eprintln!("label={label} tiers={tiers:?} effort={effort}");
    let result = (!tiers.iter().any(|tier| tier == effort))
        .then(|| format!("{label} does not support {effort} reasoning"));
    eprintln!("{result:?}");
    result
}

/// Convert a catalog model and effort into a native Antigravity model slug.
/// Parameters: model - resolved selector; effort - requested tier; catalog - live model names, labels and levels.
/// Returns: model and remaining effort, or a refusal string.
fn antigravity(
    model: Option<String>,
    effort: Option<String>,
    catalog: Vec<(String, String, Vec<String>)>,
) -> Value {
    eprintln!("model={model:?} effort={effort:?} catalog={catalog:?}");
    let mut result = json!([model, effort]);
    if let (Some(name), Some(level)) = (&model, effort.as_ref().filter(|s| !s.is_empty())) {
        for (id, label, tiers) in catalog {
            let base = id.strip_suffix("-medium").unwrap_or(&id);
            if name == &id || tiers.iter().any(|tier| name == &format!("{base}-{tier}")) {
                result = match refusal(&label, &tiers, level) {
                    Some(reason) => json!(reason),
                    None => json!([format!("{base}-{level}"), null]),
                };
                break;
            }
        }
    }
    eprintln!("{result}");
    result
}

/// Preserve each runtime's optional model and interactive defaults.
/// Parameters: kind - provider; model - explicit or resolved model; commit - commit mode; resume - continue a session.
/// Returns: keyword arguments for the launch hook.
fn options(kind: &str, model: Option<String>, commit: bool, resume: bool) -> Value {
    eprintln!("kind={kind} model={model:?} commit={commit} resume={resume}");
    let mut result = json!({});
    match kind {
        "grok" | "cline" => {
            result["interactive"] = json!(!commit);
            result["model"] = json!(model.filter(|v| !v.is_empty()));
        }
        "antigravity" => {
            result["interactive"] = json!(true);
            result["model"] = json!(model);
        }
        "vibe" => result["model"] = json!(model),
        _ => {
            if let Some(value) = model.filter(|v| !v.is_empty()) {
                result["model"] = json!(value);
            }
        }
    }
    if resume || !matches!(kind, "grok" | "cline" | "claude" | "antigravity" | "vibe") {
        result["resume"] = json!(resume);
    }
    eprintln!("{result}");
    result
}

/// Construct the Grok interactive history picker command.
/// Parameters: command - configured base argv; selectors - runtime model and effort arguments.
/// Returns: argv for the native picker.
fn picker(mut command: Vec<String>, selectors: Vec<String>) -> Vec<String> {
    eprintln!("command=<private> selectors=<private>");
    command.extend(selectors);
    command.push("/resume".into());
    eprintln!("result=<private command>");
    command
}

/// Extract a GitHub slug without forwarding remote credentials to the CLI.
/// Parameters: remote - Git origin URL.
/// Returns: owner and repository for accepted GitHub URL forms.
fn github(remote: &str) -> Option<String> {
    eprintln!("remote=<private>");
    let pattern=regex::Regex::new(r"^(?:(?:https?|ssh)://(?:[^@/\s\x1c-\x1f]+@)?github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$").unwrap();
    let result = pattern.captures(strip(remote)).map(|m| m[1].to_owned());
    eprintln!("result=<private slug>");
    result
}

/// Require both independent visibility fields to confirm public access.
/// Parameters: slug - verified origin name; payload - decoded GitHub response.
/// Returns: admission flag and repository or refusal reason.
fn visibility(slug: &str, payload: Value) -> Value {
    eprintln!("slug=<private> payload=<private>");
    let status = strip(payload["visibility"].as_str().unwrap_or("")).to_uppercase();
    let result = if payload["isPrivate"] == false && status == "PUBLIC" {
        json!([true, slug])
    } else {
        let label = if status.is_empty() {
            "not public"
        } else {
            &status
        };
        json!([false, format!("GitHub repository {slug} is {label}")])
    };
    eprintln!("result=<private visibility decision>");
    result
}

/// Prepare an OpenCode goal session pinned to its provider and variant.
/// Parameters: project - launch directory; spec - configured provider/model and optional variant.
/// Returns: session request or null for a malformed model.
fn session(project: String, spec: &str) -> Value {
    eprintln!("project={project} spec={spec}");
    let (model, variant) = spec.split_once('#').unwrap_or((spec, ""));
    let result = model.split_once('/').map_or(Value::Null, |(provider, id)| {
        let mut reference = json!({"providerID":provider,"id":id});
        if !variant.is_empty() {
            reference["variant"] = json!(variant);
        }
        json!({"location":{"directory":project},"model":reference})
    });
    eprintln!("{result}");
    result
}

/// Quote Vibe attachment paths containing Python whitespace.
/// Parameters: path - absolute image file.
/// Returns: one image mention.
fn mention(path: &str) -> String {
    eprintln!("path=<private>");
    let result = if path.chars().any(is_space) {
        format!("@'{path}'")
    } else {
        format!("@{path}")
    };
    eprintln!("result=<private mention>");
    result
}

/// Plan attachments before the caller appends a positional prompt.
/// Parameters: kind - provider; native - supports image flags; paths - validated files; header - prompt appendix heading; initial - terminal bridge option.
/// Returns: command insertion position, extra operands, prompt suffix and diagnostic mode.
fn images(kind: &str, native: bool, paths: Vec<String>, header: &str, initial: &str) -> Value {
    eprintln!("kind={kind} native={native} paths=<private> header={header} initial={initial}");
    let result = if paths.is_empty() {
        json!([null, [], "", null])
    } else if native {
        let mut args = Vec::new();
        for path in paths {
            args.extend(["--image".to_owned(), path]);
        }
        args.push("--".to_owned());
        json!([null, args, "", "native"])
    } else if kind == "antigravity" {
        let payload = crate::pyjson::dumps(&json!(paths), None, true);
        json!([1, [format!("{initial}{payload}")], "", "terminal"])
    } else {
        let mut suffix = format!("\n\n{header}");
        for path in paths {
            let entry = if kind == "vibe" {
                mention(&path)
            } else {
                crate::pyjson::dumps(&json!(path), None, true)
            };
            suffix.push_str(&format!("\n- {entry}"));
        }
        let mode = if kind == "vibe" { "mention" } else { "prompt" };
        json!([null, [], suffix, mode])
    };
    eprintln!("result=<private attachment plan>");
    result
}

/// Dispatch a typed provider request without performing external actions.
/// Parameters: operation - decoded launch operation.
/// Returns: tracker API response without events.
pub(crate) fn answer(operation: Operation) -> Value {
    eprintln!("operation=<private launch>");
    let result = match operation {
        Operation::Route(entry) => frontend::route(entry),
        Operation::Plan(launch) => frontend::plan(launch),
        Operation::PinGoal { prompt, resume } => json!(frontend::pin_goal(&prompt, resume)),
        Operation::Mention { path } => json!(mention(&path)),
        Operation::Images {
            kind,
            native,
            paths,
            header,
            initial,
        } => images(&kind, native, paths, &header, &initial),
        Operation::Vibe { prompt } => json!(vibe(prompt)),
        Operation::Prompt {
            prompt,
            recursive,
            repository,
            research,
        } => json!(compose(prompt, recursive, repository, research)),
        Operation::Antigravity {
            model,
            effort,
            catalog,
        } => antigravity(model, effort, catalog),
        Operation::Options {
            kind,
            model,
            commit,
            resume,
        } => options(&kind, model, commit, resume),
        Operation::Picker { command, selectors } => json!(picker(command, selectors)),
        Operation::Github { remote } => json!(github(&remote)),
        Operation::Visibility { slug, payload } => visibility(&slug, payload),
        Operation::Session { project, spec } => session(project, &spec),
    };
    eprintln!("result=<private launch>");
    json!({"result":result,"events":[]})
}
