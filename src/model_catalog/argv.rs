//! Normalize launcher aliases and selectors before argparse consumes prompt operands.
use super::{combined, flag, Query};
use crate::pytext::{is_space, strip};

/// Expand a numbered account command without interpreting prompt arguments.
/// Parameters: words - original command; decimal - extra Unicode decimal characters recognized by the caller.
/// Returns: new arguments, optional account number and whether to persist it.
pub(super) fn account(words: &[String], decimal: &str) -> (Vec<String>, Option<String>, bool) {
    eprintln!("words=<private command> decimal={decimal}");
    let alias = words.first().and_then(|name| {
        ["cat", "cac", "ca", "cx", "cr"]
            .into_iter()
            .find_map(|prefix| {
                let suffix = name.strip_prefix(prefix)?;
                (!suffix.is_empty()
                    && suffix
                        .chars()
                        .all(|c| c.is_ascii_digit() || decimal.contains(c)))
                .then_some((prefix, suffix))
            })
    });
    let mut args = words.to_vec();
    let result = match alias {
        Some(("cat", number)) => {
            args[0] = "codex-select".into();
            args.insert(1, number.into());
            (args, None, false)
        }
        Some((name, number)) => {
            args[0] = name.into();
            (args, Some(number.into()), matches!(name, "ca" | "cx"))
        }
        None => (args, None, false),
    };
    eprintln!("result=<private command and account>");
    result
}

/// Resolve selectors while preserving the original option operands and prompt tail.
/// Parameters: query - live model definitions, command words and operand requirements.
/// Returns: normalized arguments for the selected launcher.
pub(super) fn selectors(query: &Query) -> Vec<String> {
    eprintln!("query=<private command>");
    let mut input = query.words.iter().peekable();
    let mut output: Vec<_> = input.next().cloned().into_iter().collect();
    while let Some(word) = input.next() {
        let option = word.split_once('=').map_or(word.as_str(), |(key, _)| key);
        if word == "--" {
            output.push(word.clone());
            break;
        }
        if let Some(takes_value) = query.options.get(option) {
            output.push(word.clone());
            if *takes_value && !word.contains('=') {
                output.extend(input.next_if(|next| !next.starts_with('-')).cloned());
            }
        } else if let Some((model, effort)) = combined(query, word) {
            output.extend(["--model".into(), model.into(), format!("--{effort}")]);
        } else if let Some(model) = flag(&query.models, word)
            .filter(|_| word.starts_with('-') || query.kind == "antigravity")
        {
            output.extend(["--model".into(), model.into()]);
        } else {
            output.push(word.clone());
            break;
        }
    }
    output.extend(input.cloned());
    eprintln!("result=<private command>");
    output
}

/// Identify a repository operand without treating a flag or phrase as a slug.
/// Parameters: value - possible supergoal argument.
/// Returns: whether the token looks like a repository path.
pub(super) fn repository(value: &str) -> bool {
    eprintln!("value=<private operand>");
    let candidate = strip(value);
    let result =
        !value.starts_with('-') && candidate.contains('/') && !candidate.chars().any(is_space);
    eprintln!("result={result}");
    result
}

/// Insert a default goal operand before free-form text.
/// Parameters: words - command arguments; marker - caller's default operand token; enabled - optional parser capability.
/// Returns: normalized arguments with prompt boundaries preserved.
pub(super) fn goals(words: &[String], marker: &str, enabled: Option<bool>) -> Vec<String> {
    eprintln!("words=<private command> marker={marker} enabled={enabled:?}");
    let mut output = words.to_vec();
    let supported = enabled.unwrap_or_else(|| {
        words.first().is_some_and(|name| {
            matches!(
                name.as_str(),
                "va" | "vx"
                    | "ca"
                    | "cx"
                    | "aa"
                    | "ag"
                    | "cap"
                    | "cr"
                    | "cra"
                    | "cac"
                    | "cca"
                    | "ccr"
                    | "ccc"
                    | "cla"
                    | "clr"
                    | "clac"
                    | "ga"
                    | "gr"
                    | "gra"
                    | "gac"
                    | "ka"
                    | "qa"
                    | "qr"
                    | "qra"
                    | "qac"
                    | "oa"
                    | "ora"
                    | "oac"
                    | "na"
                    | "nr"
                    | "nra"
                    | "nac"
                    | "oca"
                    | "ocr"
                    | "ocac"
            )
        })
    });
    if supported {
        for (index, word) in words.iter().enumerate() {
            let missing = if matches!(word.as_str(), "-sg" | "--supergoal") {
                !words.get(index + 1).is_some_and(|v| repository(v))
            } else {
                word.strip_prefix("--supergoal=")
                    .is_some_and(|v| !v.is_empty() && !repository(v))
            };
            if missing {
                output.insert(index + 1, marker.into());
                break;
            }
        }
    }
    eprintln!("result=<private command>");
    output
}
