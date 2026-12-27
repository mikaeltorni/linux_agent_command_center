//! Read only explicit model and effort settings before the prompt.
use super::{labels, Query};
use crate::pytext::strip;

const TAKES_VALUE: [&str; 12] = [
    "-m",
    "--model",
    "-c",
    "--config",
    "--effort",
    "--thinking",
    "--reasoning-effort",
    "--variant",
    "--id",
    "--session-id",
    "--session",
    "--permission-mode",
];

/// Scan leading options, stopping at positional text or a malformed argument.
/// Parameters: words - original argument vector, with non-text boundaries marked as a terminator.
/// Returns: explicit model and last applicable effort override.
fn selectors(words: &[String]) -> (Option<&str>, Option<&str>) {
    eprintln!("words=<private command>");
    let mut args = words.iter().skip(1);
    let mut result = (None, None);
    while let Some(token) = args.next() {
        if matches!(token.as_str(), "--" | "--prompt") || !token.starts_with('-') {
            break;
        }
        let (flag, inline) = token
            .split_once('=')
            .map_or((token.as_str(), None), |(name, value)| (name, Some(value)));
        if !TAKES_VALUE.contains(&flag) {
            continue;
        }
        let Some(value) = inline.or_else(|| {
            args.next()
                .map(String::as_str)
                .filter(|v| !v.starts_with('-'))
        }) else {
            break;
        };
        match flag {
            "-m" | "--model" => result.0 = Some(strip(value)),
            "--effort" | "--thinking" | "--reasoning-effort" | "--variant" => {
                result.1 = Some(strip(value))
            }
            "-c" | "--config" => {
                if let Some((key, value)) = value.split_once('=') {
                    if strip(key) == "model_reasoning_effort" {
                        result.1 = Some(strip(value).trim_matches(['"', '\'']));
                    }
                }
            }
            _ => {}
        }
    }
    eprintln!("result=<explicit selectors>");
    result
}

/// Preserve observed model precedence and infer an effort tier only when none was explicit.
/// Parameters: query - live catalog, initial model and effort, observed flag and launch arguments.
/// Returns: normalized model and effort.
pub(super) fn dimensions(query: &Query) -> (String, String) {
    eprintln!("query=<selectors>");
    let (model, effort) = selectors(&query.words);
    let selected = if query.enabled == Some(true) {
        strip(&query.value)
    } else {
        model.unwrap_or_else(|| strip(&query.value))
    };
    let mut tier = effort
        .unwrap_or_else(|| strip(&query.effort))
        .to_lowercase();
    if tier.is_empty() {
        tier = labels::split(query, model.unwrap_or(selected)).1.to_owned();
        if tier.is_empty() && model.is_some_and(|value| value != selected) {
            tier = labels::split(query, selected).1.to_owned();
        }
    }
    let result = (selected.to_owned(), tier);
    eprintln!("result=<model and effort>");
    result
}
