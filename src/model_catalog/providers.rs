//! Assemble the selector registry once at launcher import. Keep picker order intact.
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
pub(super) struct Codex {
    rows: Vec<(String, String, String, Vec<String>, usize)>,
    accounts: usize,
    default_model: String,
}

/// Expand account and alternate-provider choices from the shared Codex table.
/// Parameters: codex - launcher choices and account boundary; ladder - ordered effort names.
/// Returns: all compatible choices and the account-only subset.
fn codex_models(codex: &Codex, ladder: &[Value]) -> (Value, Value) {
    eprintln!("codex=<catalog> ladder={ladder:?}");
    let rows: Vec<_> = codex
        .rows
        .iter()
        .map(|(id, label, note, aliases, count)| {
            let tiers = &ladder[..(*count).min(ladder.len())];
            json!([id, id, label, note, aliases, tiers, ""])
        })
        .collect();
    let accounts = &rows[..codex.accounts.min(rows.len())];
    eprintln!("compatible={} accounts={}", rows.len(), accounts.len());
    (json!(rows), json!(accounts))
}

/// Link picker aliases, provider defaults and command families to their model tables.
/// Parameters: codex - shared launcher definitions.
/// Returns: ordered registry consumed by the argument parser, help and runtime selectors.
pub(super) fn definitions(codex: &Codex) -> Value {
    eprintln!("codex=<catalog>");
    let mut registry: Value =
        serde_json::from_str(include_str!("providers.json")).expect("built-in provider catalog");
    let ladder: Vec<_> = registry["tiers"]
        .as_array()
        .unwrap()
        .iter()
        .map(|tier| tier[0].clone())
        .collect();
    let (compatible, accounts) = codex_models(codex, &ladder);
    registry["compatible"] = compatible;
    registry["models"]["codex"] = accounts;
    registry["default_models"]["codex"] = json!(codex.default_model);
    // Picker rows contain flag, label, alias, upstream id, efforts and vision support.
    let mut vibe = Vec::new();
    for row in registry["presets"].as_array().unwrap() {
        let flag = row[0].as_str().unwrap().trim_start_matches('-');
        vibe.push(json!([flag, row[2], row[1], "", [], row[4], ""]));
    }
    registry["models"]["vibe"] = Value::Array(vibe);
    let mut commands = json!({});
    let mut efforts = json!({});
    for (kind, profile) in registry["profiles"].as_object().unwrap() {
        efforts[kind] = profile[2].clone();
        for command in profile[1].as_array().unwrap() {
            commands[command.as_str().unwrap()] = profile[0].clone();
        }
    }
    registry["commands"] = commands;
    registry["efforts"] = efforts;
    registry["ladder"] = Value::Array(ladder);
    eprintln!("registry=<provider definitions>");
    registry
}
