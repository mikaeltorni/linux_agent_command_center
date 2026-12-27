//! Runtime selectors use the launcher's live model definitions, including local overrides.
mod argv;
mod labels;
mod timing;
mod providers;
mod vibe;

use crate::pytext::strip;
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
struct Model {
    flag: String,
    model: String,
    label: String,
    note: String,
    spellings: Vec<String>,
    resolved: String,
    efforts: Option<Vec<String>>,
}

#[derive(Deserialize)]
struct Tier {
    name: String,
    suffix: String,
    flags: Vec<String>,
}

#[derive(Deserialize, Debug)]
#[serde(rename_all = "snake_case")]
enum Action {
    Definitions,
    Account,
    Selectors,
    Timing,
    Goals,
    Repository,
    Normalize,
    Supported,
    Resolve,
    Flag,
    Combined,
    Split,
    List,
    PublicOnly,
    Clean,
    Metadata,
    Pronounce,
    Display,
    Preset,
    Environment,
    Launch,
}

#[derive(Deserialize)]
pub(super) struct Query {
    action: Action,
    codex: Option<providers::Codex>,
    #[serde(default)]
    words: Vec<String>,
    #[serde(default)]
    options: std::collections::HashMap<String, bool>,
    enabled: Option<bool>,
    kind: String,
    value: String,
    models: Vec<Model>,
    provider_catalog: bool,
    tiers: Vec<Tier>,
    #[serde(default)]
    defaults: Vec<String>,
    #[serde(default)]
    aliases: Vec<(String, String)>,
    #[serde(default)]
    effort: String,
    persistent: Option<(String, String)>,
    #[serde(default)]
    presets: Vec<vibe::Preset>,
    launch: Option<vibe::Launch>,
}

/// Resolve one exact flag, preserving an explicitly empty provider default.
/// Parameters: models - current catalog; value - selector spelling.
/// Returns: resolved id if recognized.
fn flag<'a>(models: &'a [Model], value: &str) -> Option<&'a str> {
    eprintln!("models={} value=<selector>", models.len());
    let name = value.trim_start_matches('-');
    let result = models
        .iter()
        .find(|m| m.spellings.iter().any(|s| s == name))
        .map(|m| m.resolved.as_str());
    eprintln!("matched={}", result.is_some());
    result
}

/// Parse a model and tier together, giving whole names priority.
/// Parameters: query - model and tier catalog; token - candidate selector.
/// Returns: resolved id and tier when both are present.
fn combined<'a>(query: &'a Query, token: &str) -> Option<(&'a str, &'a str)> {
    eprintln!("query=<catalog> token=<private selector>");
    let value = token.strip_prefix('-').unwrap_or(token);
    let mut result = None;
    if flag(&query.models, value).is_none() {
        let mut suffixes: Vec<_> = query
            .tiers
            .iter()
            .flat_map(|t| [(&t.suffix, &t.name), (&t.name, &t.name)])
            .collect();
        suffixes.sort_by_key(|(suffix, _)| std::cmp::Reverse(suffix.chars().count()));
        result = suffixes.into_iter().find_map(|(suffix, name)| {
            let model = flag(&query.models, value.strip_suffix(suffix)?)?;
            Some((model, name.as_str()))
        });
    }
    eprintln!("matched={}", result.is_some());
    result
}

/// Apply model-specific reasoning support before provider defaults.
/// Parameters: query - model and provider tier definitions.
/// Returns: supported tiers in ascending strength.
fn supported(query: &Query) -> &[String] {
    eprintln!("query=<selector>");
    let model = flag(&query.models, &query.value)
        .filter(|s| !s.is_empty())
        .unwrap_or(&query.value);
    let result = query
        .models
        .iter()
        .filter(|m| m.resolved == model)
        .find_map(|m| m.efforts.as_deref())
        .unwrap_or(&query.defaults);
    eprintln!("{result:?}");
    result
}

/// Choose a compatible tier without upgrading a known effort where possible.
/// Parameters: query - provider, model and requested reasoning level.
/// Returns: the effective tier or an empty string for disabled reasoning.
fn resolve(query: &Query) -> &str {
    eprintln!("query=<selector>");
    let allowed = supported(query);
    let requested = &query.effort;
    let tier = query
        .aliases
        .iter()
        .rev()
        .find(|(from, _)| from == requested)
        .map_or(requested, |(_, to)| to);
    let result = if query.kind == "codex"
        && query
            .persistent
            .as_ref()
            .is_some_and(|(m, t)| m == &query.value && t == requested)
    {
        requested.as_str()
    } else if allowed.is_empty() || requested.is_empty() {
        ""
    } else if allowed.contains(tier) {
        tier
    } else if let Some(rank) = query.tiers.iter().position(|t| &t.name == tier) {
        allowed
            .iter()
            .rev()
            .find(|candidate| query.tiers[..=rank].iter().any(|t| &t.name == *candidate))
            .unwrap_or(&allowed[0])
    } else {
        &allowed[allowed.len() - 1]
    };
    eprintln!("result=<tier>");
    result
}

/// Format help for a launcher's current catalog.
/// Parameters: query - command and model definitions.
/// Returns: multiline reference with aligned flags.
fn list(query: &Query) -> String {
    eprintln!("query=<catalog>");
    let mut lines = vec![format!("{} models:", query.value)];
    for m in &query.models {
        let note = if m.note.is_empty() {
            String::new()
        } else {
            format!(" [{}]", m.note)
        };
        lines.push(format!("  -{:<30} {}{note}", m.flag, m.model));
    }
    let result = lines.join("\n");
    eprintln!("lines={}", lines.len());
    result
}

/// Resolve a spelling or preserve an unrecognized tier.
/// Parameters: query - tier spelling and definitions.
/// Returns: canonical name or no selection for blank input.
fn normalize(query: &Query) -> Option<&str> {
    eprintln!("query=<tier>");
    let value = strip(&query.value);
    let result = query
        .tiers
        .iter()
        .find(|t| t.name == value || t.suffix == value || t.flags.iter().any(|f| f == value))
        .map(|t| t.name.as_str())
        .or_else(|| (!value.is_empty()).then_some(value));
    eprintln!("selected={}", result.is_some());
    result
}

/// Classify provider models restricted to public repositories.
/// Parameters: value - model id with optional variant.
/// Returns: whether the provider requires a public project.
fn public_only(value: &str) -> bool {
    eprintln!("value=<model>");
    let base = strip(value.split('#').next().unwrap_or_default()).to_lowercase();
    let result = base.starts_with("opencode/") && base.ends_with("-free");
    eprintln!("{result}");
    result
}

/// Route decoded catalog requests from launcher and status consumers.
/// Parameters: query - current definitions and operation.
/// Returns: native API response with no tracker events.
pub(super) fn answer(query: Query) -> Value {
    eprintln!("query={:?}", query.action);
    let value = &query.value;
    let result = match query.action {
        Action::Definitions => query
            .codex
            .as_ref()
            .map(providers::definitions)
            .unwrap_or(Value::Null),
        Action::Normalize => json!(normalize(&query)),
        Action::Supported => json!(supported(&query)),
        Action::Resolve => json!(resolve(&query)),
        Action::Flag => json!(flag(&query.models, value)),
        Action::Combined => json!(combined(&query, value)),
        Action::Account => json!(argv::account(&query.words, value)),
        Action::Selectors => json!(argv::selectors(&query)),
        Action::Timing => json!(timing::dimensions(&query)),
        Action::Goals => json!(argv::goals(&query.words, value, query.enabled)),
        Action::Repository => json!(argv::repository(value)),
        Action::Split => json!(labels::split(&query, value)),
        Action::List => json!(list(&query)),
        Action::PublicOnly => json!(public_only(value)),
        Action::Clean => json!(labels::clean(value)),
        Action::Metadata => json!(labels::metadata(&query)),
        Action::Pronounce => json!(labels::pronounce(value)),
        Action::Display => json!(labels::display(&query)),
        Action::Preset => json!(vibe::preset(&query.presets, value)),
        Action::Environment => json!(vibe::environment(&query)),
        Action::Launch => json!(vibe::launch(&query)),
    };
    let reply = json!({"result":result,"events":[]});
    eprintln!("reply=<catalog result>");
    reply
}
