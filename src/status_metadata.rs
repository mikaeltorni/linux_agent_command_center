//! Project and title choices for the model status bar.
use crate::{
    placement::{registry, resolve::canonical},
    pytext::strip,
    sessions::titles::collapse,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{collections::BTreeMap, path::Path};

type Fields = BTreeMap<String, Value>;
type Catalog = (Fields, Fields);

#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Projects {
        document: Value,
    },
    Merge {
        catalogs: Vec<Catalog>,
    },
    Canonical {
        path: String,
    },
    Lookup {
        path: String,
        mapping: Fields,
        tag: bool,
    },
    Title {
        summary: String,
        label: String,
        project: String,
        kind: String,
        limit: usize,
    },
    Branch {
        worktree: String,
    },
}

/// Resolve a checkout's HEAD directly without launching Git.
/// Parameters: worktree - checkout directory.
/// Returns: local branch or short detached commit, empty on missing HEAD.
fn branch(worktree: &str) -> String {
    eprintln!("worktree=<private>");
    let root = strip(worktree);
    let git = Path::new(root).join(".git");
    let dir = if root.is_empty() {
        None
    } else if git.is_file() {
        std::fs::read_to_string(&git).ok().and_then(|pointer| {
            strip(&pointer)
                .strip_prefix("gitdir:")
                .map(|path| Path::new(root).join(strip(path)))
        })
    } else {
        Some(git)
    };
    let head = dir
        .and_then(|path| std::fs::read_to_string(path.join("HEAD")).ok())
        .unwrap_or_default();
    let head = strip(&head);
    let result = if head.starts_with("ref:") {
        strip(head.splitn(3, '/').last().unwrap_or_default()).to_owned()
    } else {
        head.chars().take(10).collect()
    };
    eprintln!("result=<private>");
    result
}

/// Index effective project metadata independently for each display field.
/// Parameters: document - legacy project notes.
/// Returns: workspace and tag maps overlaid with shared preferences.
fn projects(document: Value) -> Catalog {
    eprintln!("document=<private>");
    let legacy: Vec<_> = document["projects"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|v| v.is_object())
        .cloned()
        .collect();
    let mut spaces = Fields::new();
    let mut tags = Fields::new();
    for row in registry::project_rows(&legacy, None).unwrap_or(legacy) {
        let path = strip(row["path"].as_str().unwrap_or_default()).trim_end_matches('/');
        if path.is_empty() {
            continue;
        }
        let workspace = &row["workspace"];
        if workspace.is_i64() || workspace.is_u64() {
            spaces.insert(path.to_owned(), workspace.clone());
        }
        let label = strip(row["label"].as_str().unwrap_or_default());
        if !label.is_empty() {
            tags.insert(path.to_owned(), json!(label));
        }
    }
    eprintln!("result=<private maps>");
    (spaces, tags)
}

/// Prefer the nearest explicit checkout assignment before the canonical repository.
/// Parameters: path - checkout; mapping - known assignments; tag - skip blank labels.
/// Returns: matched field or null.
fn lookup(path: &str, mapping: Fields, tag: bool) -> Value {
    eprintln!("path=<private> mapping=<private> tag={tag}");
    let cleaned = strip(path).trim_end_matches('/');
    let repo = canonical(cleaned);
    let result = [cleaned, &repo]
        .into_iter()
        .filter(|path| !path.is_empty())
        .flat_map(|path| Path::new(path).ancestors())
        .find_map(|ancestor| {
            let key = ancestor.to_str()?;
            mapping
                .get(if key.is_empty() { "." } else { key })
                .filter(|v| !v.is_null() && (!tag || *v != ""))
        })
        .cloned()
        .unwrap_or_default();
    eprintln!("result=<private>");
    result
}

/// Pick a shared summary or a clipped fallback for one row.
/// Parameters: summary - saved title; label - launch label; project - project name; kind - provider; limit - fallback length.
/// Returns: whether to format a summary and the chosen text.
fn title(summary: &str, label: &str, project: &str, kind: &str, limit: usize) -> Value {
    eprintln!("summary=<private> label=<private> project=<private> kind={kind} limit={limit}");
    let summary = strip(summary);
    let result = if !summary.is_empty() && summary != format!("({kind})") {
        json!([true, summary])
    } else {
        let text = [label, project]
            .into_iter()
            .map(collapse)
            .find(|s| !s.is_empty())
            .map(|s| {
                if s.chars().count() > limit {
                    format!(
                        "{}…",
                        s.chars()
                            .take(limit.saturating_sub(1))
                            .collect::<String>()
                            .trim_end()
                    )
                } else {
                    s
                }
            })
            .unwrap_or_else(|| format!("({})", if kind.is_empty() { "agent" } else { kind }));
        json!([false, text])
    };
    eprintln!("result=<private>");
    result
}

/// Dispatch a typed metadata request.
/// Parameters: query - projected metadata and operation.
/// Returns: selected values for the status bar.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<private>");
    let result = match query {
        Query::Projects { document } => json!(projects(document)),
        Query::Merge { catalogs } => {
            let mut workspaces = Fields::new();
            let mut labels = Fields::new();
            for (spaces, tags) in catalogs.into_iter().rev() {
                workspaces.extend(spaces);
                labels.extend(tags);
            }
            json!([workspaces, labels])
        }
        Query::Canonical { path } => json!(canonical(&path)),
        Query::Lookup { path, mapping, tag } => lookup(&path, mapping, tag),
        Query::Title {
            summary,
            label,
            project,
            kind,
            limit,
        } => title(&summary, &label, &project, &kind, limit),
        Query::Branch { worktree } => json!(branch(&worktree)),
    };
    eprintln!("result=<private>");
    result
}
