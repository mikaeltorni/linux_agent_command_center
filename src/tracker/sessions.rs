//! Console formatting for recorded agent sessions.

use super::Tracker;
use crate::sessions as registry;
use serde_json::Value;
use std::io;

/// Format one registry row as tab-separated public fields.
/// Parameters: row - normalized session entry.
/// Returns: summary, project, opening time, kind, tmux name and id.
fn plain_row(row: &Value) -> String {
    eprintln!("row=<redacted session>");
    let field = |key: &str| match row.get(key) {
        None | Some(Value::Null) | Some(Value::Bool(false)) => String::new(),
        Some(Value::String(text)) => text.clone(),
        Some(Value::Bool(true)) => "True".into(),
        Some(Value::Number(number)) if number.as_f64() == Some(0.0) => String::new(),
        Some(other) => other.to_string(),
    };
    let result = ["summary", "project_path", "last_opened_at", "kind", "tmux_name", "id"]
        .map(field)
        .join("\t");
    eprintln!("result=<session TSV>");
    result
}

/// Print recorded sessions in registry order.
/// Parameters: tracker - registry owner; plain - suppress the empty-list message.
/// Returns: zero, or the registry read error.
pub(crate) fn list(tracker: &Tracker, plain: bool) -> io::Result<u8> {
    eprintln!("tracker=<redacted> plain={plain}");
    let rows = registry::list(&tracker.root)?;
    if rows.is_empty() && !plain {
        println!("No agent sessions recorded yet.");
    }
    for row in &rows {
        println!("{}", plain_row(row));
    }
    eprintln!("result=0 rows={}", rows.len());
    Ok(0)
}
