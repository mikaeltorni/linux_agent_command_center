//! Shared model labels for tracker metadata, speech and visual status.
use super::{vibe, Query};
use crate::pytext::{is_space, strip};
use regex::Regex;
use std::sync::LazyLock;

static PARENS: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)\([\s\x1c-\x1f]*free[\s\x1c-\x1f]*\)").unwrap());
static TOKENS: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"[A-Za-z0-9]+|[^A-Za-z0-9]+").unwrap());
static POINT: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?i)[\s\x1c-\x1f]+point[\s\x1c-\x1f]+").unwrap());
static DOT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\.").unwrap());
static DIGIT: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^\d$").unwrap());

/// Remove free-tier markers from display text only.
/// Parameters: value - model or label.
/// Returns: text without standalone free tokens or dangling separators.
pub(super) fn clean(value: &str) -> String {
    eprintln!("value=<model>");
    let text = PARENS.replace_all(value, " ");
    let retained: String = TOKENS
        .find_iter(&text)
        .map(|m| m.as_str())
        .filter(|token| !token.eq_ignore_ascii_case("free"))
        .collect();
    let result = retained
        .trim_matches(|c: char| !c.is_ascii_alphanumeric())
        .to_owned();
    eprintln!("bytes={}", result.len());
    result
}

/// Restore a catalog model's canonical tier while reporting the selected tier separately.
/// Parameters: query - current catalog; value - native model slug.
/// Returns: base id and effort, with empty effort when unmatched.
pub(super) fn split<'a>(query: &'a Query, value: &'a str) -> (&'a str, &'a str) {
    eprintln!("query=<catalog> value=<model>");
    let value = strip(value);
    let folded = value.to_lowercase();
    let mut result = (value, "");
    if let Some((stem, tier)) = folded.rsplit_once('-') {
        if let Some(level) = query.tiers.iter().find(|t| t.name == tier) {
            for spec in &query.models {
                let base = spec
                    .model
                    .rsplit_once('-')
                    .filter(|(_, end)| query.tiers.iter().any(|t| t.name.eq_ignore_ascii_case(end)))
                    .map_or(spec.model.as_str(), |(s, _)| s);
                if base == stem {
                    result = (&spec.model, &level.name);
                    break;
                }
            }
        }
    }
    eprintln!("model=<model> tier={}", result.1);
    result
}

/// Replace separators only between decimal digits, allowing adjacent versions.
/// Parameters: value - speech or visual text; pattern - separator; replacement - target spelling.
/// Returns: text with numeric separators converted.
fn decimals(value: &str, pattern: &Regex, replacement: &str) -> String {
    eprintln!("value=<text> pattern={pattern} replacement={replacement}");
    let result = pattern
        .replace_all(value, |caps: &regex::Captures<'_>| {
            let found = caps.get(0).unwrap();
            let digit = |c: char| DIGIT.is_match(&c.to_string());
            if value[..found.start()]
                .chars()
                .next_back()
                .is_some_and(digit)
                && value[found.end()..].chars().next().is_some_and(digit)
            {
                replacement.to_owned()
            } else {
                found.as_str().to_owned()
            }
        })
        .into_owned();
    eprintln!("bytes={}", result.len());
    result
}

/// Prepare version numbers for speech.
/// Parameters: value - arbitrary speech text.
/// Returns: numeric periods spoken as point.
pub(super) fn pronounce(value: &str) -> String {
    eprintln!("value=<speech>");
    let result = decimals(value, &DOT, " point ");
    eprintln!("bytes={}", result.len());
    result
}

/// Omit the redundant vendor when speaking a Claude model.
/// Parameters: kind - provider; label - humanized name.
/// Returns: name with a nonempty vendor-free alternative when available.
fn without_vendor<'a>(kind: &str, label: &'a str) -> &'a str {
    eprintln!("kind={kind} label=<model>");
    let result = if kind == "claude" {
        label
            .strip_prefix("Claude ")
            .map(strip)
            .filter(|s| !s.is_empty())
            .unwrap_or(label)
    } else {
        label
    };
    eprintln!("bytes={}", result.len());
    result
}

/// Humanize a model id outside the known catalogs.
/// Parameters: value - model id with optional provider.
/// Returns: readable words, retaining acronyms.
fn fallback(value: &str) -> String {
    eprintln!("value=<model>");
    let name = clean(value.rsplit('/').next().unwrap_or_default());
    let words = name
        .split(['-', '_'])
        .filter(|s| !s.is_empty())
        .map(|word| match word.to_lowercase().as_str() {
            "gpt" | "api" | "xs" => word.to_uppercase(),
            _ => {
                let mut chars = word.chars();
                let first = chars.next().unwrap();
                if first.is_alphabetic() {
                    format!("{}{}", first.to_uppercase(), chars.as_str())
                } else {
                    word.to_owned()
                }
            }
        })
        .collect::<Vec<_>>()
        .join(" ");
    let result = if words.is_empty() {
        value.to_owned()
    } else {
        words
    };
    eprintln!("bytes={}", result.len());
    result
}

/// Resolve metadata labels, including historical context-window tags.
/// Parameters: query - provider and raw selector.
/// Returns: human-readable name with dotted versions.
pub(super) fn metadata(query: &Query) -> String {
    eprintln!("query=<model>");
    let value = strip(&query.value);
    let base = split(query, value).0;
    let bare = value.strip_suffix("[1m]").unwrap_or(value);
    let names = [value, bare, base, base.strip_suffix("[1m]").unwrap_or(base)];
    let known = query
        .models
        .iter()
        .filter(|_| query.provider_catalog && !value.is_empty())
        .find(|m| {
            names.iter().any(|&s| {
                m.model == s
                    || m.spellings.iter().any(|item| item == s)
                    || m.model.strip_suffix("[1m]") == Some(s)
            })
        })
        .map(|m| m.label.clone());
    let label = known
        .or_else(|| {
            vibe::preset(&query.presets, value)
                .or_else(|| vibe::preset(&query.presets, bare))
                .map(|i| query.presets[i].label.clone())
        })
        .unwrap_or_else(|| fallback(value));
    let spaced = label
        .split(|c| c == '-' || is_space(c))
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join(" ");
    let result = without_vendor(&query.kind, &spaced).to_owned();
    eprintln!("bytes={}", result.len());
    result
}

/// Restore visual labels from selectors and historical spoken names.
/// Parameters: query - provider, model and display catalog.
/// Returns: display label without free-tier markers.
pub(super) fn display(query: &Query) -> String {
    eprintln!("query=<model>");
    let value = decimals(strip(&query.value), &POINT, ".");
    let (base, _) = split(query, &value);
    let folded = base.to_lowercase();
    let label = vibe::preset(&query.presets, &value)
        .map(|i| query.presets[i].label.as_str())
        .or_else(|| {
            query
                .models
                .iter()
                .filter(|_| query.provider_catalog)
                .find(|m| {
                    m.label.to_lowercase() == folded
                        || m.spellings.iter().any(|s| s.to_lowercase() == folded)
                        || without_vendor(&query.kind, &m.label.replace('-', " ")).to_lowercase()
                            == folded
                })
                .map(|m| m.label.as_str())
        });
    let result = clean(label.unwrap_or(base));
    eprintln!("bytes={}", result.len());
    result
}
