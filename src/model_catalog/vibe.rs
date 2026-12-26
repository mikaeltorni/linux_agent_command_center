//! Vibe picker aliases, launch defaults and native environment overlays.
use super::Query;
use crate::pytext::strip;
use serde::Deserialize;
use std::collections::BTreeMap;

#[derive(Deserialize)]
pub(super) struct Preset {
    flag: String,
    pub(super) label: String,
    alias: String,
    provider: String,
    levels: Vec<String>,
    vision: bool,
}

#[derive(Deserialize)]
pub(super) struct Launch {
    model: Option<String>,
    effort: Option<String>,
    active: Option<String>,
    continuing: bool,
    default_effort: String,
}

/// Look up the interactive picker row for a model.
/// Parameters: presets - ordered Vibe definitions; value - id, label or flag.
/// Returns: matching row index.
pub(super) fn preset(presets: &[Preset], value: &str) -> Option<usize> {
    eprintln!("presets={} value=<selector>", presets.len());
    let folded = strip(value).to_lowercase();
    let result = presets.iter().position(|row| {
        [
            row.flag.as_str(),
            row.flag.trim_start_matches('-'),
            &row.alias,
            &row.provider,
            &row.label,
            &row.label.replace(' ', "-"),
            &row.label.replace('-', " "),
        ]
        .iter()
        .any(|name| !name.is_empty() && name.to_lowercase() == folded)
    });
    eprintln!("{result:?}");
    result
}

/// Select the active model without treating an empty override as explicit.
/// Parameters: options - user choice and inherited model.
/// Returns: selected spelling if set.
fn selected(options: &Launch) -> Option<&str> {
    eprintln!("options=<launch>");
    let result = options
        .model
        .as_deref()
        .filter(|v| !v.is_empty())
        .or(options.active.as_deref().filter(|v| !v.is_empty()));
    eprintln!("selected={}", result.is_some());
    result
}

/// Supply defaults only for fresh launches using the default preset.
/// Parameters: query - Vibe launch request.
/// Returns: explicit or default model and thinking level.
pub(super) fn launch(query: &Query) -> (Option<&str>, Option<&str>) {
    eprintln!("query=<launch>");
    let options = query.launch.as_ref().expect("launch options");
    let mut result = (options.model.as_deref(), options.effort.as_deref());
    if !options.continuing && result.1.unwrap_or_default().is_empty() {
        match selected(options) {
            None => result = (Some(&query.presets[0].alias), Some(&options.default_effort)),
            Some(value) if preset(&query.presets, value) == Some(0) => {
                result.1 = Some(&options.default_effort)
            }
            _ => {}
        }
    }
    eprintln!("model={} effort={}", result.0.is_some(), result.1.is_some());
    result
}

/// Require a known preset supporting the requested thinking level.
/// Parameters: presets - picker definitions; model - selected spelling; effort - requested level.
/// Returns: matching row or an explanation for the launcher.
fn require_level<'a>(
    presets: &'a [Preset],
    model: &str,
    effort: &str,
) -> Result<&'a Preset, String> {
    eprintln!("presets={} model=<selector> effort=<tier>", presets.len());
    let index = preset(presets, model).ok_or_else(|| {
        let flags = presets
            .iter()
            .map(|row| row.flag.as_str())
            .collect::<Vec<_>>()
            .join(", ");
        format!("Vibe thinking flags require {flags} or the corresponding model alias")
    })?;
    let row = &presets[index];
    if !row.levels.iter().any(|level| level == effort) {
        return Err(format!(
            "{} ({}) supports {} thinking",
            row.label,
            row.flag,
            row.levels.join(", ")
        ));
    }
    eprintln!("index={index}");
    Ok(row)
}

/// Build the complete Vibe model overlay, including image capability.
/// Parameters: query - launch selections and available presets.
/// Returns: environment overrides or a validation error.
pub(super) fn environment(query: &Query) -> Result<BTreeMap<String, String>, String> {
    eprintln!("query=<launch>");
    let options = query.launch.as_ref().expect("launch options");
    let mut result = BTreeMap::new();
    if let Some(level) = options.effort.as_deref().filter(|v| !v.is_empty()) {
        let model = selected(options).unwrap_or(&query.presets[0].alias);
        let row = require_level(&query.presets, model, level)?;
        result.insert("VIBE_ACTIVE_MODEL".into(), row.alias.clone());
        for (key, value) in [
            ("ALIAS", row.alias.as_str()),
            ("NAME", &row.provider),
            ("PROVIDER", "mistral"),
            ("THINKING", level),
            ("SUPPORTS_IMAGES", if row.vision { "true" } else { "false" }),
        ] {
            result.insert(format!("VIBE_MODELS__{}__{key}", row.alias), value.into());
        }
    } else if let Some(model) = options.model.as_ref().filter(|m| !m.is_empty()) {
        result.insert("VIBE_ACTIVE_MODEL".into(), model.clone());
    }
    eprintln!("keys={:?}", result.keys());
    Ok(result)
}
