//! Console formatting for recorded agent sessions.

use super::Tracker;
use crate::pytext;
use crate::sessions as registry;
use serde_json::Value;
use std::io;

/// Public fields in their TSV order.
const FIELDS: [&str; 6] = [
    "summary",
    "project_path",
    "last_opened_at",
    "kind",
    "tmux_name",
    "id",
];

/// Format one registry row as tab-separated public fields.
/// Parameters: row - normalized session entry; version - selected data when a non-empty container needs it.
/// Returns: summary, project, opening time, kind, tmux name and id.
fn plain_row(row: &Value, version: Option<pytext::UnicodeVersion>) -> String {
    eprintln!("row=<redacted session>");
    let field = |key: &str| match row.get(key) {
        Some(Value::String(text)) => text.clone(),
        Some(value) if !registry::rows::is_empty(Some(value)) => match pytext::scalar_repr(value) {
            Some(text) => text,
            None => pytext::repr(
                value,
                version.expect("non-empty containers select a Unicode version"),
            ),
        },
        _ => String::new(),
    };
    let result = FIELDS.map(field).join("\t");
    eprintln!("result=<session TSV>");
    result
}

/// Print recorded sessions in registry order.
/// Parameters: tracker - registry owner; plain - suppress the empty-list message.
/// Returns: zero, the registry read error, or an explicit Unicode-version input error.
pub(crate) fn list(tracker: &Tracker, plain: bool) -> io::Result<u8> {
    eprintln!("tracker=<redacted> plain={plain}");
    let rows = registry::list(&tracker.root)?;
    let version = if rows.iter().any(|row| {
        FIELDS.iter().any(|key| match row.get(key) {
            Some(Value::Array(items)) => !items.is_empty(),
            Some(Value::Object(fields)) => !fields.is_empty(),
            _ => false,
        })
    }) {
        Some(pytext::UnicodeVersion::from_env()?)
    } else {
        None
    };
    if rows.is_empty() && !plain {
        println!("No agent sessions recorded yet.");
    }
    for row in &rows {
        println!("{}", plain_row(row, version));
    }
    eprintln!("result=0 rows={}", rows.len());
    Ok(0)
}
