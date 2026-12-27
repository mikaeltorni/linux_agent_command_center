//! Terminal transfer navigation shared by batch and individual transfers.
use crate::pytext::{printable::is_printable, UnicodeVersion};
use serde::Deserialize;
use serde_json::{json, Value};
use std::io;

#[derive(Deserialize)]
pub struct Input {
    stage: String,
    counts: [usize; 4],
    selected: usize,
    text: String,
    caret: usize,
    key: String,
    version: UnicodeVersion,
}

const STAGES: [&str; 4] = ["agent", "instance", "model", "effort"];

/// Locate the current stage among the available choices.
/// Parameters: input - menu position and key; stages - nonempty stage indices.
/// Returns: position in the navigation order, or an invalid menu error.
fn position(input: &Input, stages: &[usize]) -> io::Result<usize> {
    eprintln!("input=<redacted menu> stages={stages:?}");
    let index = stages
        .iter()
        .position(|&i| STAGES[i] == input.stage && input.selected < input.counts[i])
        .filter(|_| input.caret <= input.text.chars().count())
        .ok_or_else(|| {
            io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid transfer menu position",
            )
        })?;
    eprintln!("{index}");
    Ok(index)
}

/// Edit by Unicode code point, including pasted text and both terminal backspace codes.
/// Parameters: input - current prompt, caret, key and Unicode version.
/// Returns: None.
fn edit(input: &mut Input) {
    eprintln!("input=<redacted menu>");
    let mut chars: Vec<_> = input.text.chars().collect();
    match input.key.as_str() {
        "\x1b[D" => input.caret = input.caret.saturating_sub(1),
        "\x1b[C" => input.caret = (input.caret + 1).min(chars.len()),
        "\x7f" | "\x08" if input.caret > 0 => {
            input.caret -= 1;
            chars.remove(input.caret);
        }
        key if key.chars().all(|c| is_printable(c, input.version)) => {
            chars.splice(input.caret..input.caret, key.chars());
            input.caret += key.chars().count();
        }
        _ => {}
    }
    input.text = chars.into_iter().collect();
    eprintln!("None");
}

/// Apply one key to the active list, skipping unavailable stages in both directions.
/// Parameters: input - current stage, available lengths, selected row, prompt and key.
/// Returns: updated stage or terminal action, previous stage's row and edited prompt.
pub fn advance(mut input: Input) -> io::Result<Value> {
    eprintln!("input=<redacted menu>");
    let stages: Vec<_> = (0..STAGES.len()).filter(|&i| input.counts[i] > 0).collect();
    let index = position(&input, &stages)?;
    let count = input.counts[stages[index]];
    let mut next = STAGES[stages[index]];
    match input.key.as_str() {
        "" => next = "cancel",
        "\x1b" => next = index.checked_sub(1).map_or("cancel", |i| STAGES[stages[i]]),
        "\n" | "\r" => next = stages.get(index + 1).map_or("launch", |&i| STAGES[i]),
        "\x1b[A" => {
            input.selected = if input.selected == 0 {
                count - 1
            } else {
                input.selected - 1
            }
        }
        "\x1b[B" => input.selected = (input.selected + 1) % count,
        _ if input.counts[0] > 0 => edit(&mut input),
        _ => {}
    }
    let result = json!([next, input.selected, input.text, input.caret]);
    eprintln!("result=<redacted menu>");
    Ok(result)
}
