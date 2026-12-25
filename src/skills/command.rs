//! Skill files named by the shell commands of a Codex session.
use super::{literal, skill_of};
use regex_lite::Regex;
use serde_json::Value;
use std::sync::LazyLock;

/// Programs whose operands are files they print.
const READERS: [&str; 7] = ["cat", "head", "tail", "sed", "bat", "less", "more"];

/// Shell call in the JavaScript of Codex's code tool.
static SCRIPT_CALL: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r#"\btools\.exec_command\s*\(\s*\{\s*(?:"cmd"|'cmd'|cmd)\s*:\s*("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`)"#,
    )
    .expect("valid pattern")
});

/// Read the skill files that a tool call opens.
///
/// Parameters: payload - call record.
/// Returns: the skill names in reading order, each once.
pub fn skills_of_call(payload: &Value) -> Vec<String> {
    let name = payload["name"].as_str().unwrap_or_default().rsplit('.').next().unwrap_or_default();
    let mut found = Vec::new();
    if payload["type"] == "function_call" {
        let arguments: Value =
            payload["arguments"].as_str().and_then(|text| serde_json::from_str(text).ok()).unwrap_or(Value::Null);
        match name {
            "exec_command" | "shell_command" | "shell" => {
                found = skills_of_argument(arguments.get("cmd").unwrap_or(&arguments["command"]));
            }
            "read_file" => {
                let path = ["path", "file_path"].iter().find_map(|key| arguments[key].as_str().filter(|path| !path.is_empty()));
                found = skills_of_tokens(&["cat".into(), path.unwrap_or_default().into()]);
            }
            _ => {}
        }
    } else if name == "exec" {
        for call in SCRIPT_CALL.captures_iter(payload["input"].as_str().unwrap_or_default()) {
            if let Some(command) = script_text(&call[1]) {
                found.extend(skills_of_command(&command));
            }
        }
    }
    unique(found)
}

/// Keep the first of equal names.
///
/// Parameters: names - names in reading order.
/// Returns: each name once.
fn unique(names: Vec<String>) -> Vec<String> {
    let mut kept: Vec<String> = Vec::new();
    for name in names {
        if !kept.contains(&name) {
            kept.push(name);
        }
    }
    kept
}

/// Read a command given as text or as an argument list.
///
/// Parameters: command - argument of the call.
/// Returns: the skill names.
fn skills_of_argument(command: &Value) -> Vec<String> {
    match command {
        Value::String(text) => skills_of_command(text),
        Value::Array(words) => match words.as_slice() {
            [_, .., flag, script] if flag == "-lc" => script.as_str().map(skills_of_command).unwrap_or_default(),
            _ => skills_of_tokens(&words.iter().filter_map(|word| word.as_str().map(str::to_owned)).collect::<Vec<_>>()),
        },
        _ => Vec::new(),
    }
}

/// Decode a JavaScript string.
///
/// Parameters: text - string with its quotes.
/// Returns: its value, or None for a template or a wrong escape.
fn script_text(text: &str) -> Option<String> {
    match text.chars().next()? {
        '`' => (!text.contains("${")).then(|| text[1..text.len() - 1].to_owned()),
        '"' => serde_json::from_str(text).ok(),
        _ => literal::parse(text)?.as_str().map(str::to_owned),
    }
}

/// Read the skill files that a shell command prints.
///
/// Parameters: command - shell text.
/// Returns: the skill names; empty for unbalanced quotes.
fn skills_of_command(command: &str) -> Vec<String> {
    split(command).map(|tokens| skills_of_tokens(&tokens)).unwrap_or_default()
}

/// Read the skill files that split commands print.
///
/// Parameters: tokens - words and separators.
/// Returns: the skill names.
fn skills_of_tokens(tokens: &[String]) -> Vec<String> {
    let separator = |token: &String| !token.is_empty() && token.chars().all(|character| ";&|\n".contains(character));
    let names = tokens.split(separator).flat_map(operands).filter(|path| !path.contains(['$', '`', '*', '?']));
    unique(names.filter_map(|path| skill_of(path)).collect())
}

/// Read the file operands of one command.
///
/// Parameters: words - program and its arguments.
/// Returns: the files, or nothing for a program that does not print files.
fn operands(words: &[String]) -> Vec<&String> {
    let Some((program, arguments)) = words.split_first() else { return Vec::new() };
    let program = program.rsplit('/').find(|part| !part.is_empty() && *part != ".").unwrap_or_default();
    let sed = program == "sed";
    if !READERS.contains(&program) || sed && arguments.iter().any(|word| word.starts_with("-i")) {
        return Vec::new();
    }
    let mut files = Vec::new();
    // The first plain operand of sed is its script.
    let mut script_seen = !sed;
    let mut skip = false;
    for word in arguments {
        if skip {
            skip = false;
            continue;
        }
        match word.as_str() {
            ">" | ">>" | "2>" | "2>>" | ">&" => skip = true,
            "-e" | "--expression" | "-f" | "--file" if sed => (skip, script_seen) = (true, true),
            "-n" | "--lines" | "-c" | "--bytes" if matches!(program, "head" | "tail") => skip = true,
            option if option.starts_with('-') => {
                script_seen |= ["-e", "-f", "--expression=", "--file="].iter().any(|start| option.starts_with(start));
            }
            "<" | "<<" | "<<<" => {}
            _ if !script_seen => script_seen = true,
            _ => files.push(word),
        }
    }
    files
}

/// Split shell text as Python's `shlex` does with separators as own tokens.
///
/// Parameters: text - shell text.
/// Returns: the tokens, or None for an open quote or escape.
fn split(text: &str) -> Option<Vec<String>> {
    let mut tokens = Vec::new();
    let mut characters = text.chars().peekable();
    // A quoted empty word is a token, so a started word is not only its text.
    let mut word: Option<String> = None;
    while let Some(character) = characters.next() {
        match character {
            ' ' | '\t' | '\r' => tokens.extend(word.take()),
            '#' => {
                tokens.extend(word.take());
                // The line end belongs to the comment.
                characters.by_ref().find(|&next| next == '\n');
            }
            ';' | '&' | '|' | '<' | '>' | '\n' => {
                tokens.extend(word.take());
                let mut separator = character.to_string();
                while let Some(next) = characters.next_if(|next| ";&|<>\n".contains(*next)) {
                    separator.push(next);
                }
                tokens.push(separator);
            }
            '\\' => word.get_or_insert_default().push(characters.next()?),
            '\'' | '"' => {
                let word = word.get_or_insert_default();
                loop {
                    match characters.next()? {
                        end if end == character => break,
                        '\\' if character == '"' => {
                            let next = characters.next()?;
                            if next != '"' && next != '\\' {
                                word.push('\\');
                            }
                            word.push(next);
                        }
                        other => word.push(other),
                    }
                }
            }
            other => word.get_or_insert_default().push(other),
        }
    }
    tokens.extend(word);
    Some(tokens)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Quotes, comments and separators split as in Python.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn splits_like_shlex() {
        let words = split("cat 'a b'/\"c\\\"\\d\" ''&&x\\ y #z\nq<1").expect("balanced");
        assert_eq!(words, ["cat", "a b/c\"\\d", "", "&&", "x y", "q", "<", "1"]);
        assert_eq!(split("cat 'open"), None);
    }

    /// Only files that a reader prints count.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_only_operands_of_readers() {
        assert_eq!(skills_of_command("sed -n 1,9p a/SKILL.md; head -n b/SKILL.md c/skill.md"), ["a", "c"]);
        assert!(skills_of_command("echo a/SKILL.md; sed -i s/x/y/ b/SKILL.md; cat > c/SKILL.md; cat $X/SKILL.md").is_empty());
    }
}
