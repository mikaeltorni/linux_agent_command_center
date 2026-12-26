//! The `acc ca instance` command.
//!
//! The caller prints the reply. It also opens a terminal or reloads a session when the reply asks for it.

use super::{create, login, registry, renumber, INSTANCE_ENV, PRIMARY};
use serde_json::{json, Value};
use std::path::Path;

const PROGRAM: &str = "acc ca instance";
const ACTIONS: &str = "{create,login,list,priority,remove,move,retarget}";
const HELP: &str = "
Manage extra ChatGPT Codex logins (isolated CODEX_HOME).

positional arguments:
  {create,login,list,priority,remove,move,retarget}
    create              provision a new Codex home and open its login console
    login               open instance N's login console; press Enter there to sign in
    list                show registered Codex account instances
    priority            query, set or clear the preferred CX account
    remove              delete extra instance N completely
    move                renumber instance FROM onto free id TO, preserving conversations in the
                        moved home
    retarget            select instance N and reload one wrapped session onto that login

options:
  -h, --help            show this help message and exit
";

/// The words one action accepts.
struct Syntax {
    name: &'static str,
    usage: &'static str,
    /// Names of the positional operands; `N|clear` is optional.
    operands: &'static [&'static str],
    /// Options and whether each takes a value.
    options: &'static [(&'static str, bool)],
}

const SYNTAX: [Syntax; 7] = [
    Syntax { name: "create", usage: "[--label LABEL] [--no-login]", operands: &[], options: &[("--label", true), ("--no-login", false)] },
    Syntax { name: "login", usage: "instance_id", operands: &["instance_id"], options: &[] },
    Syntax { name: "list", usage: "[--json]", operands: &[], options: &[("--json", false)] },
    Syntax { name: "priority", usage: "[N|clear]", operands: &["N|clear"], options: &[] },
    Syntax { name: "remove", usage: "[--keep-home] instance_id", operands: &["instance_id"], options: &[("--keep-home", false)] },
    Syntax { name: "move", usage: "FROM TO", operands: &["FROM", "TO"], options: &[] },
    Syntax {
        name: "retarget", usage: "[--session SESSION] [--tmux TMUX] [--no-reload] instance_id", operands: &["instance_id"],
        options: &[("--session", true), ("--tmux", true), ("--no-reload", false)],
    },
];

/// Decoded words of one action.
struct Words {
    numbers: Vec<i64>,
    options: Vec<(&'static str, String)>,
}

impl Words {
    /// Find an option.
    /// Parameters: name - option with its dashes.
    /// Returns: its last value, empty for a switch, or None when it was not given.
    fn option(&self, name: &str) -> Option<&str> {
        self.options.iter().rev().find(|(known, _)| *known == name).map(|(_, value)| value.as_str())
    }
}

/// Build the reply for the caller.
/// Parameters: code - exit status; out - standard output; err - standard error.
/// Returns: the reply object.
fn reply(code: i32, out: String, err: String) -> Value {
    json!({"code": code, "out": out, "err": err})
}

/// Run the command.
/// Parameters: root - tracker state directory; arguments - words after `instance`.
/// Returns: `code`, `out` and `err`, with `login` or `retarget` when the caller has more to do.
pub fn run(root: &Path, arguments: &[String]) -> Value {
    let Some(first) = arguments.first() else {
        return reply(2, String::new(), format!("usage: {PROGRAM} {ACTIONS} ...\n"));
    };
    let usage = format!("usage: {PROGRAM} [-h] {ACTIONS} ...\n");
    if is_help(first) {
        return reply(0, usage + HELP, String::new());
    }
    let Some(syntax) = SYNTAX.iter().find(|syntax| syntax.name == first) else {
        let names = SYNTAX.map(|syntax| format!("'{}'", syntax.name)).join(", ");
        let reason = if first.starts_with('-') {
            "the following arguments are required: action".to_owned()
        } else {
            format!("argument action: invalid choice: '{first}' (choose from {names})")
        };
        return reply(2, String::new(), format!("{usage}{PROGRAM}: error: {reason}\n"));
    };
    let own = format!("usage: {PROGRAM} {} [-h] {}\n", syntax.name, syntax.usage);
    if arguments[1..].iter().any(|word| is_help(word)) {
        return reply(0, own, String::new());
    }
    match parse(syntax, &arguments[1..]) {
        Err(reason) => reply(2, String::new(), format!("{own}{PROGRAM} {}: error: {reason}\n", syntax.name)),
        Ok(words) => perform(root, syntax.name, &words)
            .unwrap_or_else(|error| reply(2, String::new(), format!("{PROGRAM}: {error}\n"))),
    }
}

/// Tell whether a word asks for help.
/// Parameters: word - one argument.
/// Returns: whether it does.
fn is_help(word: &str) -> bool {
    word == "-h" || word == "--help"
}

/// Decode the words of one action.
/// Parameters: syntax - what it accepts; arguments - its words.
/// Returns: the decoded words, or what is wrong with them.
fn parse(syntax: &Syntax, arguments: &[String]) -> Result<Words, String> {
    let mut words = Words { numbers: Vec::new(), options: Vec::new() };
    let mut remaining = arguments.iter();
    while let Some(word) = remaining.next() {
        if word.starts_with("--") {
            let (name, inline) = word.split_once('=').map_or((word.as_str(), None), |(name, value)| (name, Some(value)));
            let Some((name, valued)) = syntax.options.iter().find(|(known, _)| *known == name) else {
                return Err(format!("unrecognized arguments: {word}"));
            };
            let value = match (valued, inline) {
                (true, Some(value)) => value.to_owned(),
                (true, None) => remaining.next().filter(|value| !value.starts_with('-')).cloned()
                    .ok_or_else(|| format!("argument {name}: expected one argument"))?,
                (false, None) => String::new(),
                (false, Some(value)) => return Err(format!("argument {name}: ignored explicit argument '{value}'")),
            };
            words.options.push((name, value));
            continue;
        }
        let Some(operand) = syntax.operands.get(words.numbers.len()) else {
            return Err(format!("unrecognized arguments: {word}"));
        };
        // Zero stands for "clear": it is what a cleared preference is stored as.
        let number = if *operand == "N|clear" && word == "clear" { Some(0) } else { word.trim().parse().ok() };
        words.numbers.push(number.ok_or_else(|| format!("argument {operand}: instance id must be an integer, not '{word}'"))?);
    }
    let missing = &syntax.operands[words.numbers.len()..];
    if !missing.is_empty() && missing != ["N|clear"] {
        return Err(format!("the following arguments are required: {}", missing.join(", ")));
    }
    Ok(words)
}

/// Run one decoded action.
/// Parameters: root - tracker state directory; action - its name; words - decoded words.
/// Returns: the reply, or why the action was refused.
fn perform(root: &Path, action: &str, words: &Words) -> Result<Value, String> {
    let id = words.numbers.first().copied();
    let first = id.unwrap_or(PRIMARY);
    let out = match action {
        "list" => {
            let reserved = registry::reserved(root);
            let rows: Vec<Value> = registry::list(root).into_iter()
                .filter(|row| registry::number(row.get("id")).is_some_and(|id| !reserved.contains(&id)))
                .collect();
            if words.option("--json").is_some() {
                serde_json::to_string_pretty(&json!({"instances": rows})).map_err(|error| error.to_string())? + "\n"
            } else {
                table(&rows)
            }
        }
        "create" => return create_account(root, words),
        "login" => return open_login(root, first),
        "priority" => match id {
            Some(id) => format!("{}\n", registry::prefer(root, id)?),
            None => format!("{}\n", registry::preferred(root)),
        },
        "remove" => {
            let row = renumber::remove(root, first, words.option("--keep-home").is_some())?;
            format!("removed Codex instance {} home={}\n", row["id"], text(&row, "home"))
        }
        "move" => {
            let row = renumber::renumber(root, first, words.numbers[1])?;
            format!("moved Codex instance {first} to {} home={}\n", row["id"], text(&row, "home"))
        }
        _ => {
            registry::require_selectable(root, first)?;
            let mut answer = reply(0, String::new(), String::new());
            answer["retarget"] = json!({
                "id": first, "session": words.option("--session").unwrap_or("").trim(),
                "tmux": words.option("--tmux").unwrap_or("").trim(), "reload": words.option("--no-reload").is_none(),
            });
            return Ok(answer);
        }
    };
    Ok(reply(0, out, String::new()))
}

/// Read a text field.
/// Parameters: row - account row; key - field name.
/// Returns: the text, empty when it is missing.
fn text<'a>(row: &'a Value, key: &str) -> &'a str {
    row[key].as_str().unwrap_or("")
}

/// Create an account and ask for its login terminal.
/// Parameters: root - tracker state directory; words - decoded words.
/// Returns: the reply, or why the account could not be made.
fn create_account(root: &Path, words: &Words) -> Result<Value, String> {
    let row = create::create(root, words.option("--label").unwrap_or(""))?;
    let label = text(&row, "label");
    let shown = if label.is_empty() { String::new() } else { format!(" label={label}") };
    let mut out = format!(
        "created Codex instance {id} home={home}{shown}\nlaunch with: {INSTANCE_ENV}={id} ca \"your prompt\"\n",
        id = row["id"], home = text(&row, "home"),
    );
    if words.option("--no-login").is_some() {
        return Ok(reply(0, out, String::new()));
    }
    out.push_str("press Enter in the new console to sign in, then run the command above.\n");
    let mut answer = open_login(root, registry::number(row.get("id")).unwrap_or(PRIMARY))?;
    answer["out"] = out.into();
    Ok(answer)
}

/// Ask for the login terminal of one account.
/// Parameters: root - tracker state directory; id - account number.
/// Returns: the reply; `login` holds the account number when a terminal must be opened.
fn open_login(root: &Path, id: i64) -> Result<Value, String> {
    let claim = login::claim_console(root, id)?;
    if claim["open"] == true {
        return Ok(reply(0, format!("Codex login console for instance {id} is already open\n"), String::new()));
    }
    let mut answer = reply(0, format!("opened Codex login console for instance {id}; press Enter there to sign in\n"), String::new());
    answer["login"] = id.into();
    Ok(answer)
}

/// Draw the account list.
/// Parameters: rows - public account rows.
/// Returns: the table with a final line break.
fn table(rows: &[Value]) -> String {
    if rows.is_empty() {
        return "No Codex instances registered.\n".into();
    }
    let mut lines = String::from("ID  SEL LABEL     LOGIN              HOME\n");
    for row in rows {
        let or = |text: &str, other: &str| if text.is_empty() { other.to_owned() } else { text.to_owned() };
        let label = or(text(row, "label"), if row["builtin"] == true { "primary" } else { "-" });
        let account = or(text(row, "account"), if row["logged_in"] == true { "logged in" } else { "not logged in" });
        let marker = if row["selected"] == true { "*" } else { " " };
        let id = row["id"].to_string();
        lines.push_str(&format!("{id:<3} {marker:<3} {label:<9} {account:<17} {}\n", text(row, "home")));
    }
    lines
}
