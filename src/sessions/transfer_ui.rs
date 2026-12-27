//! Transfer overlay choices and terminal presentation.
use serde::Deserialize;
use serde_json::{json, Value};
use std::collections::HashMap;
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
    Receiver {
        agents: Vec<(String, String)>,
        catalogs: HashMap<String, Vec<Choice>>,
        positions: HashMap<String, usize>,
    },
    Frame(Menu),
}

#[derive(Deserialize)]
pub struct Menu {
    stage: Stage,
    positions: HashMap<String, usize>,
    agents: Vec<(String, String)>,
    accounts: Vec<(String, i64, bool)>,
    models: Vec<Choice>,
    efforts: Vec<Choice>,
    harness: String,
    model: Option<String>,
    source_count: Option<i64>,
    text: String,
    caret: usize,
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Stage {
    Agent,
    Instance,
    Model,
    Effort,
}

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
        Request::Receiver {
            agents,
            catalogs,
            positions,
        } => receiver(agents, catalogs, positions),
        Request::Frame(menu) => frame(menu),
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

/// Resolve a remembered selection or the first marked row.
/// Parameters: positions - previous cursor indices; slot - list identity; rows - selectable entries.
/// Returns: selected index, falling back to zero for an empty list.
fn cursor<T>(positions: &HashMap<String, usize>, slot: &str, rows: &[(String, T, bool)]) -> usize {
    eprintln!("positions=<redacted> slot=<redacted> rows=<redacted>");
    let index = positions
        .get(slot)
        .copied()
        .filter(|&i| i < rows.len())
        .or_else(|| rows.iter().position(|row| row.2))
        .unwrap_or(0);
    eprintln!("{index}");
    index
}

/// Choose the receiver before requesting its supported reasoning efforts.
/// Parameters: agents - receiver rows; catalogs - models by receiver; positions - remembered indices.
/// Returns: harness, current model and whether to offer Codex accounts.
fn receiver(
    agents: Vec<(String, String)>,
    catalogs: HashMap<String, Vec<Choice>>,
    positions: HashMap<String, usize>,
) -> Value {
    eprintln!("agents=<redacted> catalogs=<redacted> positions=<redacted>");
    let index = positions.get("agent").copied().unwrap_or(0);
    let harness = agents.get(index).map_or("", |row| row.1.as_str());
    let model = catalogs.get(harness).and_then(|rows| {
        rows.get(cursor(&positions, &format!("model:{harness}"), rows))
            .map(|row| &row.1)
    });
    let result = json!([harness, model, harness == "ca"]);
    eprintln!("result=<redacted receiver>");
    result
}

/// Project one interactive menu and its navigation context.
/// Parameters: menu - active choices, remembered positions and optional batch size.
/// Returns: ANSI frame, cursor slot, current index, stage sizes and selected account and effort.
fn frame(menu: Menu) -> Value {
    eprintln!("menu=<redacted>");
    let batch = menu.source_count.is_some();
    let heading = menu
        .source_count
        .map(|n| format!("Transfer {n} STOPPED Codex window(s) to account"))
        .unwrap_or_default();
    let effort_slot = json!(["effort", menu.harness, menu.model]).to_string();
    let effort = cursor(&menu.positions, &effort_slot, &menu.efforts);
    let account = cursor(&menu.positions, "instance", &menu.accounts);
    let counts = [
        menu.agents.len(),
        menu.accounts.len(),
        menu.models.len(),
        menu.efforts.len(),
    ];
    let (slot, selected, instruction, labels) = match menu.stage {
        Stage::Agent => (
            "agent".to_owned(),
            menu.positions.get("agent").copied().unwrap_or(0),
            "Transfer session to agent (Up/Down agent, Enter select, Esc cancel)",
            menu.agents.into_iter().map(|row| row.0).collect(),
        ),
        Stage::Instance => (
            "instance".to_owned(),
            account,
            if batch {
                "Choose Codex account (Up/Down CX, Enter transfer, Esc cancel)"
            } else {
                "Choose Codex account (Up/Down CX, Enter select, Esc back)"
            },
            menu.accounts.iter().map(|row| row.0.clone()).collect(),
        ),
        Stage::Model => {
            let slot = format!("model:{}", menu.harness);
            let index = cursor(&menu.positions, &slot, &menu.models);
            (
                slot,
                index,
                "Choose receiver model (Up/Down model, Enter select, Esc back)",
                menu.models.into_iter().map(|row| row.0).collect(),
            )
        }
        Stage::Effort => (
            effort_slot,
            effort,
            "Choose reasoning effort (Up/Down effort, Enter launch, Esc back)",
            menu.efforts.iter().map(|row| row.0.clone()).collect(),
        ),
    };
    let output = screen(Screen {
        heading,
        instruction: instruction.into(),
        labels,
        selected,
        text: (!batch).then_some(menu.text),
        caret: menu.caret,
    });
    let result = json!([
        output,
        slot,
        selected,
        counts,
        menu.accounts.get(account).map(|row| row.1),
        menu.efforts.get(effort).map(|row| &row.1)
    ]);
    eprintln!("result=<redacted frame>");
    result
}
