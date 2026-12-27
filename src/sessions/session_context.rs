//! Decide how a saved session is displayed and where it reopens.
use super::titles::collapse;
use crate::project::{self, Query};
use crate::pytext::strip;
use crate::state::{expand_home, home_dir};
use crate::worktree::git::resolve;
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::path::Path;

#[derive(Deserialize)]
#[serde(tag = "step", rename_all = "snake_case")]
pub enum Request {
    Restore {
        project: String,
        kind: String,
        codex: Vec<String>,
    },
    Status {
        live: bool,
        restorable: bool,
    },
    Attach {
        source: String,
        nested: bool,
        notes: bool,
    },
    Inventory {
        names: BTreeSet<String>,
        exclude: Option<String>,
        rows: Vec<String>,
    },
    Title {
        project: String,
        name: String,
        summary: String,
        kind: String,
        runtime: String,
        supported: Vec<String>,
    },
    Resolve {
        path: String,
    },
    Transcript {
        path: String,
        project: String,
    },
    Recovery {
        summary: String,
        prompt: String,
        pending: String,
        kind: String,
        feature: String,
    },
    Patch {
        id: String,
        label: String,
        feature: String,
        expected: Value,
    },
    Change {
        current: String,
        desired: String,
    },
    Receivers {
        source: String,
        rows: Vec<(String, Option<String>)>,
    },
}

/// Pin Codex-style providers to their primary checkout.
/// Parameters: project - launch folder; kind - provider; codex - providers using Codex restore.
/// Returns: working directory and environment overrides.
fn restore(project: String, kind: String, codex: Vec<String>) -> Value {
    eprintln!("project=<private> kind={kind} codex={codex:?}");
    let path = strip(&project);
    let mut folder = path.to_owned();
    let mut env = json!({});
    if !path.is_empty() && codex.iter().any(|key| key == strip(&kind)) {
        folder = project::answer(&Query::Root { path: folder });
        if !folder.is_empty() {
            env = json!({"ACC_PROJECT_PATH": folder,
                "ACC_AGENT_PROJECT_NAME": Path::new(&folder).file_name().unwrap_or_default().to_string_lossy()});
        }
    }
    eprintln!("result=<private restore context>");
    json!([folder, env])
}

/// Normalize title inputs while preserving the launch folder separately from the display name.
/// Parameters: project - launch folder; name - fallback name; summary - saved title; kind - runtime;
/// runtime - conversation ID; supported - providers with worktree histories.
/// Returns: launch and display paths, summary, provider and eligible conversation.
fn title(
    project: String,
    name: String,
    summary: String,
    kind: String,
    runtime: String,
    supported: Vec<String>,
) -> Value {
    eprintln!("project=<private> name=<private> summary=<private> kind={kind} runtime=<private> supported={supported:?}");
    let path = strip(&project);
    let display = if path.is_empty() { strip(&name) } else { path };
    let kind = strip(&kind);
    let id = if supported.iter().any(|key| key == kind) {
        strip(&runtime)
    } else {
        ""
    };
    let text = if summary.is_empty() {
        "(no summary)".to_owned()
    } else {
        collapse(&summary)
    };
    eprintln!("result=<private title context>");
    json!([path, display, text, kind, id])
}

/// Resolve a possibly missing launch folder and preserve the original on failure.
/// Parameters: path - directory from tmux or provider history.
/// Returns: absolute directory where possible.
fn absolute(path: &str) -> String {
    eprintln!("path=<private>");
    let result = resolve(&expand_home(path, &home_dir()))
        .map(|dir| dir.to_string_lossy().into_owned())
        .unwrap_or_else(|_| path.to_owned());
    eprintln!("result=<private>");
    result
}

/// Allow late labels only for placeholders or a truncated copy of the launch prompt.
/// Parameters: summary - saved label; prompt - original launch prompt; pending - pending label;
/// kind - provider; feature - workflow scope.
/// Returns: eligible workflow key or empty text.
fn recovery(
    summary: String,
    prompt: String,
    pending: String,
    kind: String,
    feature: String,
) -> String {
    eprintln!("summary=<private> prompt=<private> pending={pending} kind={kind} feature=<private>");
    let summary = strip(&summary);
    let copy = project::answer(&Query::Clean { text: prompt });
    let fallback = summary.is_empty()
        || summary == pending
        || summary == format!("({kind})")
        || (!copy.is_empty() && summary.chars().eq(copy.chars().take(120)));
    let result = if fallback {
        strip(&feature).to_string()
    } else {
        String::new()
    };
    eprintln!("result=<private>");
    result
}

/// Compare the two title versions before scheduling worktree placement.
/// Parameters: current - displayed name; desired - refreshed name.
/// Returns: whether the name changed and whether a worktree appeared.
fn change(current: String, desired: String) -> Value {
    eprintln!("current=<private> desired=<private>");
    let suffix = " - no worktree";
    let result = json!([
        current != desired,
        current.ends_with(suffix) && !desired.ends_with(suffix)
    ]);
    eprintln!("{result}");
    result
}

/// Route typed context queries without receiving the full registry or process environment.
/// Parameters: request - decoded launch or display facts.
/// Returns: context, update or decision for the caller.
pub(super) fn answer(request: Request) -> Value {
    eprintln!("request=<private>");
    let result = match request {
        Request::Restore {
            project,
            kind,
            codex,
        } => restore(project, kind, codex),
        Request::Status { live, restorable } => json!(if live {
            "live"
        } else if restorable {
            "reopen"
        } else {
            "gone"
        }),
        Request::Attach {
            source,
            nested,
            notes,
        } => json!(!strip(&source).is_empty() || nested || !notes),
        Request::Inventory {
            mut names,
            exclude,
            rows,
        } => {
            if let Some(name) = exclude.filter(|v| !v.is_empty()) {
                names.remove(&name);
            }
            json!(rows
                .iter()
                .enumerate()
                .filter_map(|(i, name)| names.contains(name).then_some(i))
                .collect::<Vec<_>>())
        }
        Request::Title {
            project,
            name,
            summary,
            kind,
            runtime,
            supported,
        } => title(project, name, summary, kind, runtime, supported),
        Request::Resolve { path } => json!(absolute(&path)),
        Request::Transcript { path, project } => {
            let folder = absolute(&path);
            json!([folder, folder == absolute(&project)])
        }
        Request::Recovery {
            summary,
            prompt,
            pending,
            kind,
            feature,
        } => json!(recovery(summary, prompt, pending, kind, feature)),
        Request::Patch {
            id,
            label,
            feature,
            expected,
        } => {
            json!({"id":id,"set":{"summary":label},"expected":expected,"expected_env":{"ACC_FEATURE_KEY":feature}})
        }
        Request::Change { current, desired } => change(current, desired),
        Request::Receivers { source, rows } => json!(rows
            .into_iter()
            .filter_map(|(name, parent)| (parent.as_ref() == Some(&source)).then_some(name))
            .collect::<Vec<_>>()),
    };
    eprintln!("result=<private session context>");
    result
}
