//! Focused-window matching and dispatch for terminal title operations.
use super::clients;
use crate::project::{self, Query};
use crate::pytext::{is_space, printable::is_printable, strip, UnicodeVersion};
use serde::Deserialize;
use serde_json::{json, Value};
use std::cmp::Reverse;
use std::path::Path;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Clients {
        payload: String,
    },
    Environment {
        pid: i64,
    },
    Rename {
        name: String,
        title: String,
        version: UnicodeVersion,
    },
    Current {
        name: String,
    },
    Kitty(clients::Kitty),
    WriteTty {
        tty: String,
        title: String,
    },
    Clean {
        title: String,
        limit: i64,
        version: UnicodeVersion,
    },
    Ranked {
        title: String,
        rows: Vec<(String, String, String)>,
    },
    Candidates {
        title: String,
        summaries: Vec<String>,
        targets: Vec<String>,
        version: UnicodeVersion,
    },
    Live {
        title: String,
        names: Vec<String>,
    },
    Published {
        title: String,
        composed: String,
        version: UnicodeVersion,
    },
}

/// Collapse Python whitespace in a summary or title.
/// Parameters: text - private display text.
/// Returns: single-spaced text.
pub(crate) fn collapse(text: &str) -> String {
    eprintln!("text=<redacted>");
    let result = text
        .split(is_space)
        .filter(|word| !word.is_empty())
        .collect::<Vec<_>>()
        .join(" ");
    eprintln!("result=<redacted>");
    result
}

/// Clean terminal controls and clip by code point, preserving Python negative slices.
/// Parameters: title - composed text; limit - character budget; version - Python Unicode data.
/// Returns: printable terminal title.
pub(super) fn clean(title: &str, limit: i64, version: UnicodeVersion) -> String {
    eprintln!("title=<redacted> limit={limit} version={version:?}");
    let mut result: String = collapse(title)
        .chars()
        .filter(|&c| is_printable(c, version))
        .collect();
    let size = result.chars().count() as i64;
    if size > limit {
        let end = limit.saturating_sub(3);
        let count = if end < 0 { (size + end).max(0) } else { end };
        result = result.chars().take(count as usize).collect();
        result.truncate(result.trim_end_matches(is_space).len());
        result.push_str("...");
    }
    eprintln!("result=<redacted>");
    result
}

/// Ignore a changing decimal worktree count at the end of the title.
/// Parameters: title - exact displayed title.
/// Returns: stable title identity.
fn identity(title: &str) -> &str {
    eprintln!("title=<redacted>");
    let result = title
        .rsplit_once(" ·")
        .filter(|(_, count)| !count.is_empty() && count.bytes().all(|c| c.is_ascii_digit()))
        .map_or(title, |(base, _)| base);
    eprintln!("result=<redacted>");
    result
}

/// Rank duplicate prefixes using project and tmux clues without scanning transcripts.
/// Parameters: title - focused title; rows - summary, project path and tmux name in registry order.
/// Returns: best index, preferring earlier entries on ties.
fn ranked(title: &str, rows: Vec<(String, String, String)>) -> Option<usize> {
    eprintln!("title=<redacted> rows=<redacted>");
    let result = rows
        .into_iter()
        .enumerate()
        .filter_map(|(i, (summary, project, tmux))| {
            let summary = collapse(&summary);
            if summary.is_empty() || !title.starts_with(&summary) {
                return None;
            }
            let project = Path::new(&project)
                .file_name()
                .and_then(|s| s.to_str())
                .unwrap_or("");
            let matches = |text: &str| !text.is_empty() && title.contains(text);
            Some((matches(project), matches(strip(&tmux)), Reverse(i)))
        })
        .max()
        .map(|(_, _, i)| i.0);
    eprintln!("{result:?}");
    result
}

/// Narrow transfer lookups before reading live windows or reconstructing titles.
/// Parameters: title - focused title; summaries - saved descriptions; version - Python Unicode data.
/// Returns: ordered matching registry indices.
fn candidates(title: &str, summaries: Vec<String>, version: UnicodeVersion) -> Vec<usize> {
    eprintln!("title=<redacted> summaries=<redacted> version={version:?}");
    let wanted = identity(title);
    let result = summaries
        .into_iter()
        .enumerate()
        .filter_map(|(i, text)| {
            let description = project::answer(&Query::Description {
                text: collapse(&text),
            });
            let prefix = clean(&description, 255, version);
            [prefix.as_str(), &clean(&prefix, 120, version)]
                .iter()
                .any(|p| {
                    wanted
                        .strip_prefix(*p)
                        .is_some_and(|tail| tail.is_empty() || tail.starts_with(" - "))
                })
                .then_some(i)
        })
        .collect();
    eprintln!("{result:?}");
    result
}

/// Match historical title limits and today's composed title.
/// Parameters: title - focused title; composed - reconstructed title; version - Python Unicode data.
/// Returns: whether a published variant identifies this session.
fn published(title: &str, composed: &str, version: UnicodeVersion) -> bool {
    eprintln!("title=<redacted> composed=<redacted> version={version:?}");
    let wanted = identity(title);
    let result = identity(composed) == wanted
        || [255, 200, 120]
            .into_iter()
            .any(|limit| identity(&clean(composed, limit, version)) == wanted);
    eprintln!("{result}");
    result
}

/// Build exact tmux targets for plausible rows only.
/// Parameters: title - focused title; summaries - descriptions; targets - registry tmux names; version - Unicode data.
/// Returns: candidate indices paired with exact tmux targets.
fn queries(
    title: &str,
    summaries: Vec<String>,
    targets: Vec<String>,
    version: UnicodeVersion,
) -> Value {
    eprintln!("title=<redacted> summaries=<redacted> targets=<redacted> version={version:?}");
    let result = candidates(title, summaries, version)
        .into_iter()
        .map(|index| {
            let name = targets.get(index).map_or("", |name| strip(name));
            let target = if name.is_empty() {
                String::new()
            } else {
                format!("={name}:")
            };
            json!([index, target])
        })
        .collect();
    eprintln!("result=<redacted targets>");
    result
}

/// Classify exact live matches before any transcript reconstruction.
/// Parameters: title - focused title; names - current tmux titles.
/// Returns: lookup action and matching index when unique.
fn live(title: &str, names: Vec<String>) -> Value {
    eprintln!("title=<redacted> names=<redacted>");
    let wanted = identity(title);
    let mut matches = names
        .iter()
        .enumerate()
        .filter_map(|(i, name)| (identity(name) == wanted).then_some(i));
    let result = match (matches.next(), matches.next()) {
        (None, _) => json!(["compose", null]),
        (Some(index), None) => json!(["found", index]),
        _ => json!(["ambiguous", null]),
    };
    eprintln!("{result:?}");
    result
}

/// Dispatch typed title operations.
/// Parameters: operation - decoded title query.
/// Returns: native reply envelope.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<redacted>");
    let result = match operation {
        Operation::Clients { payload } => json!(clients::clients(&payload)),
        Operation::Environment { pid } => json!(crate::outline::targets::environment(pid)),
        Operation::Rename {
            name,
            title,
            version,
        } => json!(clients::rename(&name, &title, version)),
        Operation::Current { name } => json!(clients::current(&name)),
        Operation::Kitty(settings) => json!(clients::kitty(settings)),
        Operation::WriteTty { tty, title } => json!(clients::write_tty(&tty, &title)),
        Operation::Clean {
            title,
            limit,
            version,
        } => json!(clean(&title, limit, version)),
        Operation::Ranked { title, rows } => json!(ranked(&title, rows)),
        Operation::Candidates {
            title,
            summaries,
            targets,
            version,
        } => queries(&title, summaries, targets, version),
        Operation::Live { title, names } => json!(live(&title, names)),
        Operation::Published {
            title,
            composed,
            version,
        } => json!(published(&title, &composed, version)),
    };
    eprintln!("result=<redacted title response>");
    json!({"result":result,"events":[]})
}
