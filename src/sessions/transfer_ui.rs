//! Transfer overlay choices and terminal presentation.
use serde::Deserialize;
use serde_json::{json, Value};
use std::fmt::Write;

type Choice = (String, String, bool);
type Chip = (String, i64, [u8; 3]);

#[derive(Deserialize)]
#[serde(tag = "step", rename_all = "snake_case")]
pub enum Request {
    Quota {
        chips: Vec<Chip>,
    },
    Choices {
        models: bool,
        rows: Vec<Choice>,
        preferred: Option<String>,
    },
    Move {
        count: i64,
        current: i64,
        direction: i64,
        wrap: bool,
    },
    Default {
        flags: Vec<bool>,
    },
    Screen(Screen),
}

#[derive(Deserialize)]
pub struct Screen {
    heading: String,
    instruction: String,
    labels: Vec<String>,
    selected: usize,
    text: Option<String>,
    caret: usize,
}

/// Route a typed menu request.
/// Parameters: request - picker rows, navigation state or display fields.
/// Returns: rendered text, selection index or overlay choices.
pub(super) fn answer(request: Request) -> Value {
    eprintln!("request=<redacted picker>");
    let result = match request {
        Request::Quota { chips } => quota(chips),
        Request::Choices {
            models,
            rows,
            preferred,
        } => choices(models, rows, preferred),
        Request::Move {
            count,
            current,
            direction,
            wrap,
        } => move_by(count, current, direction, wrap),
        Request::Default { flags } => {
            json!(flags.iter().position(|&selected| selected).unwrap_or(0))
        }
        Request::Screen(fields) => screen(fields),
    };
    eprintln!("result=<redacted picker>");
    result
}

/// Draw escaped quota labels using the shared rate limit palette.
/// Parameters: chips - escaped labels, percentages and RGB colors.
/// Returns: Pango markup or a missing usage label.
fn quota(chips: Vec<Chip>) -> Value {
    eprintln!("chips=<redacted quota>");
    let labels: Vec<_> = chips.into_iter().map(|(label, left, [r,g,b])| {
        format!("<span foreground=\"#000000\" background=\"#{r:02x}{g:02x}{b:02x}\"> {label} {left}% </span>")
    }).collect();
    let result = if labels.is_empty() {
        "Usage unavailable".to_owned()
    } else {
        labels.join("  ")
    };
    eprintln!("result=<redacted quota>");
    Value::String(result)
}

/// Resolve model captions and the most recent compatible effort.
/// Parameters: models - model selector rather than effort; rows - labels, IDs and default flags; preferred - prior ID.
/// Returns: visible label and ID pairs with selected index and sensitivity.
fn choices(models: bool, mut rows: Vec<Choice>, preferred: Option<String>) -> Value {
    eprintln!("models={models} rows=<redacted> preferred=<redacted>");
    if !models && !rows.is_empty() && !rows.iter().any(|row| row.2) {
        rows.insert(0, ("Default".into(), String::new(), true));
    }
    let selected = preferred
        .filter(|id| !id.is_empty())
        .and_then(|id| rows.iter().position(|row| row.1 == id))
        .or_else(|| rows.iter().rposition(|row| row.2))
        .unwrap_or(0);
    let entries: Vec<_> = rows
        .into_iter()
        .map(|(mut label, value, _)| {
            if models && !label.starts_with("Configured — ") {
                if let Some(end) = label.find(" — ") {
                    label.truncate(end);
                }
            }
            (label, value)
        })
        .collect();
    let result = json!([entries, selected, entries.len() > 1]);
    eprintln!("result=<redacted choices>");
    result
}

/// Cycle model shortcuts and bound effort steps at either endpoint.
/// Parameters: count - available options; current - current row; direction - signed step; wrap - allow cycling.
/// Returns: next row, or the unchanged selection for an empty list.
fn move_by(count: i64, current: i64, direction: i64, wrap: bool) -> Value {
    eprintln!("count={count} current={current} direction={direction} wrap={wrap}");
    let target = current.saturating_add(direction);
    let result = if count <= 0 {
        current
    } else if wrap {
        target.rem_euclid(count)
    } else {
        target.clamp(0, count - 1)
    };
    eprintln!("{result}");
    json!(result)
}

/// Draw one terminal frame with a Unicode code point caret.
/// Parameters: fields - title, key guide, rows, selection and optional editor.
/// Returns: complete ANSI frame.
fn screen(fields: Screen) -> Value {
    eprintln!("fields=<redacted frame>");
    let mut output = String::from("\x1b[2J\x1b[H");
    if !fields.heading.is_empty() {
        writeln!(output, "{}", fields.heading).unwrap();
    }
    writeln!(output, "{}", fields.instruction).unwrap();
    if fields.text.is_some() {
        output.push_str("Type extra instructions; Left/Right edit text\n");
    }
    output.push('\n');
    for (index, label) in fields.labels.into_iter().enumerate() {
        let marker = if index == fields.selected { '>' } else { ' ' };
        writeln!(output, "{marker} {label}").unwrap();
    }
    if let Some(mut text) = fields.text {
        let offset = text
            .char_indices()
            .nth(fields.caret)
            .map_or(text.len(), |(i, _)| i);
        text.insert(offset, '█');
        writeln!(output, "\nExtra instructions: {text}").unwrap();
    }
    eprintln!("result=<redacted frame>");
    Value::String(output)
}
