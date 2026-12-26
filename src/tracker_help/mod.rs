//! Operator reference data and formatting for the live dispatcher.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::HashMap;

type Rows = Vec<(String, String)>;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Reference { compat: String },
    Flags { groups: Vec<Rows> },
    Environment { variables: Rows, commands: Rows },
    Wrappers { entries: Rows },
}

/// Resolve shared model catalogs and per-harness environment settings.
/// Parameters: compat - current compatibility catalog identifier.
/// Returns: ordered operator reference.
fn reference(compat: String) -> Value {
    eprintln!("compat={compat}");
    let mut data: Value =
        serde_json::from_str(include_str!("reference.json")).expect("help reference");
    for family in data["families"].as_array_mut().expect("harness families") {
        if family["model_catalog"] == "@compat" {
            family["model_catalog"] = json!(compat);
        }
    }
    for harness in ["CA", "CCA", "CLA", "QA", "OA", "NA", "OCA", "GA"] {
        data["GLOBAL_ENVIRONMENT"][format!("ACC_PP_{harness}")] = json!(format!(
            "programming-prompt action for {} (enable, disable, or status override)",
            harness.to_lowercase()
        ));
    }
    eprintln!("result=<command metadata>");
    data
}

/// Combine repeated flags in discovery order using the latest nonempty description.
/// Parameters: groups - option rows for each registered launcher.
/// Returns: labels and descriptions annotated with command coverage.
fn flags(groups: Vec<Rows>) -> Rows {
    eprintln!("groups=<parser metadata>");
    let total = groups.len();
    let mut positions = HashMap::new();
    let mut seen: Vec<(String, String, usize)> = Vec::new();
    for (label, doc) in groups.into_iter().flatten() {
        let index = *positions.entry(label.clone()).or_insert_with(|| {
            seen.push((label, String::new(), 0));
            seen.len() - 1
        });
        let (_, previous, count) = &mut seen[index];
        *count += 1;
        if !doc.is_empty() {
            *previous = doc;
        }
    }
    let rows = seen
        .into_iter()
        .map(|(label, mut doc, count)| {
            if count != total {
                if !doc.is_empty() {
                    doc.push(' ');
                }
                doc.push_str(&format!("[{count}/{total} commands]"));
            }
            (label, doc)
        })
        .collect();
    eprintln!("result=<parser metadata>");
    rows
}

/// Format a list of named commands or wrappers.
/// Parameters: title - section heading; entries - ordered descriptions.
/// Returns: section lines with surrounding spacing.
fn section(title: &str, entries: Rows) -> Vec<String> {
    eprintln!("title={title} entries={entries:?}");
    let mut lines = vec![title.to_owned(), String::new()];
    lines.extend(
        entries
            .into_iter()
            .map(|(name, doc)| format!("  {name} — {doc}")),
    );
    lines.push(String::new());
    eprintln!("result={lines:?}");
    lines
}

/// Render variable descriptions followed by registered environment commands.
/// Parameters: variables - ordered settings; commands - parser descriptions.
/// Returns: complete environment section.
fn environment(variables: Rows, commands: Rows) -> Vec<String> {
    eprintln!("variables={variables:?} commands={commands:?}");
    let mut lines = vec!["ENVIRONMENT".to_owned(), String::new()];
    for (name, doc) in variables {
        lines.extend([format!("  {name}"), format!("      {doc}")]);
    }
    lines.push(String::new());
    lines.extend(section("ENVIRONMENT COMMANDS", commands));
    eprintln!("result={lines:?}");
    lines
}

/// Dispatch a typed operator reference request.
/// Parameters: operation - selected help operation and metadata.
/// Returns: native bridge response.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<reference metadata>");
    let result = match operation {
        Operation::Reference { compat } => reference(compat),
        Operation::Flags { groups } => json!(flags(groups)),
        Operation::Environment {
            variables,
            commands,
        } => json!(environment(variables, commands)),
        Operation::Wrappers { entries } => {
            json!(section("INSTALLED WRAPPERS WITHOUT A SUBCOMMAND", entries))
        }
    };
    eprintln!("result=<reference metadata>");
    json!({"result":result,"events":[]})
}
