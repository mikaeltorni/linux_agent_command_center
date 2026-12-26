//! Review totals and colored change details for AFK agent cards.

use serde::Deserialize;
use serde_json::{json, Value};

const UNPUSHED_COLOR: &str = "#7cc4ff";
const UNREVIEWED_COLOR: &str = "#f5c451";
const ADDITIONS_COLOR: &str = "#4ade80";
const DELETIONS_COLOR: &str = "#f87171";

/// One request from the Python AFK compatibility module.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Validate one published count.
    ChangeCount { value: Value },
    /// Join current review totals to agent rows.
    Attach { entries: Value, summaries: Value },
    /// Format one row's colored review segments.
    Segments { row: Value, commit_label: String },
}

/// Answer one AFK review request.
/// Parameters: operation - decoded action and arguments.
/// Returns: the standard native result-and-events reply.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::ChangeCount { .. } => "change_count",
        Operation::Attach { .. } => "attach",
        Operation::Segments { .. } => "segments",
    };
    eprintln!("afk::review::answer action={action}");
    let result = match operation {
        Operation::ChangeCount { value } => json!(change_count(&value)),
        Operation::Attach { entries, summaries } => attach_review_stats(entries, &summaries),
        Operation::Segments { row, commit_label } => review_segments(&row, &commit_label),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::review::answer replied=true");
    reply
}

/// Accept a non-negative JSON integer, including integers beyond u64.
/// Parameters: value - decoded JSON field.
/// Returns: decimal count text, or None for booleans, fractions and negatives.
fn change_count(value: &Value) -> Option<String> {
    eprintln!(
        "afk::review::change_count value_type={}",
        match value {
            Value::Null => "null",
            Value::Bool(_) => "bool",
            Value::Number(_) => "number",
            Value::String(_) => "string",
            Value::Array(_) => "array",
            Value::Object(_) => "object",
        }
    );
    let number = value.as_number()?;
    let text = number.to_string();
    let result = if text.bytes().all(|byte| byte.is_ascii_digit()) {
        Some(text)
    } else {
        number
            .as_i64()
            .filter(|count| *count >= 0)
            .map(|count| count.to_string())
    };
    eprintln!("afk::review::change_count result={result:?}");
    result
}

/// Join review totals only when their worktree list is current.
/// Parameters: entries - agent rows; summaries - totals by tmux name.
/// Returns: the agent rows with matching review_stats attached.
fn attach_review_stats(mut entries: Value, summaries: &Value) -> Value {
    eprintln!(
        "afk::review::attach_review_stats entries={} summaries={}",
        entries.as_array().map_or(0, Vec::len),
        summaries.as_object().map_or(0, serde_json::Map::len),
    );
    if let (Some(rows), Some(totals)) = (entries.as_array_mut(), summaries.as_object()) {
        for row in rows {
            let Some(row) = row.as_object_mut() else {
                continue;
            };
            let Some(name) = row.get("tmux_name").and_then(Value::as_str) else {
                continue;
            };
            let Some(stats) = totals.get(name).filter(|stats| stats.is_object()) else {
                continue;
            };
            let Some(paths) = row.get("review_worktrees").and_then(Value::as_array) else {
                continue;
            };
            if !paths.is_empty() && stats.get("paths").and_then(Value::as_array) == Some(paths) {
                row.insert("review_stats".into(), stats.clone());
            }
        }
    }
    eprintln!(
        "afk::review::attach_review_stats result_rows={}",
        entries.as_array().map_or(0, Vec::len),
    );
    entries
}

/// Build the colored change details shown by the AFK card.
/// Parameters: row - joined agent row; commit_label - singular commit wording.
/// Returns: groups of `[text, color]` pairs.
fn review_segments(row: &Value, commit_label: &str) -> Value {
    eprintln!(
        "afk::review::review_segments tmux_name={:?} commit_label={commit_label:?}",
        row.get("tmux_name").and_then(Value::as_str),
    );
    let mut groups = Vec::new();
    if let Some(unpushed) = row
        .get("worktree_unpushed")
        .and_then(change_count)
        .filter(|count| nonzero(count))
    {
        groups.push(json!([[format!("↑{unpushed}"), UNPUSHED_COLOR]]));
    }
    let empty = json!({});
    let stats = row
        .get("review_stats")
        .filter(|stats| stats.is_object())
        .unwrap_or(&empty);
    let commits = stats.get("commits").and_then(change_count);
    let additions = stats.get("additions").and_then(change_count);
    let deletions = stats.get("deletions").and_then(change_count);
    if let Some(commits) = commits
        .as_ref()
        .filter(|count| nonzero(count) && !commit_label.is_empty())
    {
        let plural = if commits == "1" { "" } else { "s" };
        groups.push(json!([[
            format!("{commits} {commit_label}{plural}"),
            UNREVIEWED_COLOR
        ]]));
    }
    if let (Some(commits), Some(additions), Some(deletions)) = (&commits, &additions, &deletions) {
        if nonzero(commits) || nonzero(additions) || nonzero(deletions) {
            groups.push(json!([
                [format!("+{additions}"), ADDITIONS_COLOR],
                [format!("-{deletions}"), DELETIONS_COLOR]
            ]));
        }
    }
    let result = Value::Array(groups);
    eprintln!("afk::review::review_segments result={result}");
    result
}

/// Return whether decimal count text represents a nonzero value.
/// Parameters: count - validated decimal count.
/// Returns: true when any digit is nonzero.
fn nonzero(count: &str) -> bool {
    eprintln!("afk::review::nonzero count={count}");
    let result = count.bytes().any(|byte| matches!(byte, b'1'..=b'9'));
    eprintln!("afk::review::nonzero result={result}");
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify malformed counts, stale paths and formatted review details.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn joins_only_current_stats_and_formats_counts() {
        eprintln!("parameters=none");
        assert_eq!(change_count(&json!(true)), None);
        assert_eq!(change_count(&json!(-1)), None);
        assert_eq!(change_count(&json!(1.5)), None);
        assert_eq!(change_count(&json!(0)).as_deref(), Some("0"));
        let stats = json!({"paths": ["/w/a"], "commits": 2, "additions": 3, "deletions": 4});
        let entries = json!([{"tmux_name": "acc-a", "review_worktrees": ["/w/b"]}]);
        assert_eq!(
            attach_review_stats(entries, &json!({"acc-a": stats}))[0].get("review_stats"),
            None
        );
        let row = json!({"worktree_unpushed": 1, "review_stats": stats});
        assert_eq!(
            review_segments(&row, "unreviewed commit"),
            json!([
                [["↑1", UNPUSHED_COLOR]],
                [["2 unreviewed commits", UNREVIEWED_COLOR]],
                [["+3", ADDITIONS_COLOR], ["-4", DELETIONS_COLOR]],
            ])
        );
        eprintln!("None");
    }
}
