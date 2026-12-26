//! Finds the windows meant by `acc w` and describes them.

use super::{Row, ids, in_progress, integer, read_json, text};
use serde_json::{Value, json};
use std::path::Path;

/// Windows asked for on the command line.
#[derive(Debug, PartialEq)]
pub enum Selection {
    All,
    /// First and last workspace, starting at 1.
    Workspaces(i64, i64),
    Ids(Vec<i64>),
}

/// Read a selector: `all`, `WS1-3` or `2,4`.
///
/// Parameters: selector - text from the command line.
/// Returns: the selection, or nothing for any other text.
pub fn parse(selector: &str) -> Option<Selection> {
    let word = selector.trim().to_lowercase();
    if word == "all" {
        return Some(Selection::All);
    }
    let number = |text: &str| {
        let text = text.trim();
        text.bytes().all(|byte| byte.is_ascii_digit()).then(|| text.parse().ok())?
    };
    if let Some((first, last)) = word.strip_prefix("ws").and_then(|range| range.split_once('-')) {
        let (first, last) = (number(first)?, number(last)?);
        return (first >= 1 && last >= first).then_some(Selection::Workspaces(first, last));
    }
    word.split(',').map(number).collect::<Option<_>>().map(Selection::Ids)
}

/// Find the agents of a selection among windows that still work.
///
/// Parameters: selection - windows asked for; windows - published windows.
/// Returns: the shown numbers, and the identities unless one is missing or finished.
fn resolve(selection: &Selection, windows: &[Row]) -> (Vec<i64>, Option<Vec<String>>) {
    let working = |row: &&Row| in_progress(row) && !text(row, "instance_id").is_empty();
    if let Selection::Ids(numbers) = selection {
        let find = |number: &i64| {
            let shown = windows.iter().find(|row| integer(row.get("display_id")) == Some(*number));
            shown.filter(working).map(|row| text(row, "instance_id"))
        };
        return (numbers.clone(), numbers.iter().map(find).collect());
    }
    let mut found: Vec<(i64, String)> = windows
        .iter()
        .filter(working)
        .filter(|row| match selection {
            Selection::Workspaces(first, last) => {
                integer(row.get("desktop")).is_some_and(|desktop| (*first..=*last).contains(&(desktop + 1)))
            }
            _ => true,
        })
        .filter_map(|row| Some((integer(row.get("display_id"))?, text(row, "instance_id"))))
        .collect();
    found.sort();
    found.dedup_by_key(|(number, _)| *number);
    let (numbers, names): (Vec<_>, Vec<_>) = found.into_iter().unzip();
    let names = Some(names).filter(|names| !names.is_empty());
    (numbers, names)
}

/// Find the snapshot row of a window.
///
/// Parameters: window - published window; snapshot - agent status snapshot.
/// Returns: the row, empty when the snapshot does not know the agent.
fn status(window: &Row, snapshot: &Value) -> Row {
    let note = ["note_id", "instance_id"].map(|name| text(window, name));
    let Some(note) = note.iter().find(|note| !note.is_empty()) else { return Row::new() };
    let named = snapshot["by_note_id"][note].as_object();
    let listed = || {
        let rows = snapshot["entries"].as_array()?.iter().filter_map(Value::as_object);
        rows.into_iter().find(|row| ["note_id", "tmux_name", "key"].iter().any(|name| text(row, name) == *note))
    };
    named.or_else(listed).cloned().unwrap_or_default()
}

/// Describe one window in a line of `name=value` fields.
///
/// Parameters: number - shown number; window - published window; row - its snapshot row.
/// Returns: the line.
fn describe(number: i64, window: &Row, row: &Row) -> String {
    let either = |name| Some(text(row, name)).filter(|text| !text.is_empty()).unwrap_or_else(|| text(window, name));
    let raw = |row: &Row, name: &str| match row.get(name) {
        None | Some(Value::Null) => "None".to_owned(),
        Some(value) => value.as_str().map_or_else(|| value.to_string(), str::to_owned),
    };
    let estimate = row.get("task_time_estimate").and_then(Value::as_object).cloned().unwrap_or_default();
    let state = Some(text(&estimate, "status")).filter(|state| !state.is_empty());
    let skills: Vec<&str> =
        row.get("loaded_skills").and_then(Value::as_array).into_iter().flatten().filter_map(Value::as_str).collect();
    [
        format!("id={number}"),
        format!("instance={}", text(window, "instance_id")),
        format!("note={}", text(window, "note_id")),
        format!("desktop={}", raw(window, "desktop")),
        format!("x={}", raw(window, "x")),
        format!("y={}", raw(window, "y")),
        format!("phase={}", either("phase")),
        format!("reason={}", text(row, "phase_reason")),
        format!("tmux={}", either("tmux_name")),
        format!("project={}", text(row, "project_path")),
        format!("estimate={}", state.as_deref().unwrap_or("unavailable")),
        format!("remaining_seconds={}", raw(&estimate, "remaining_seconds")),
        format!("label={}", text(&estimate, "label")),
        format!("skills={}", skills.join(",")),
    ]
    .join(" ")
}

/// Answer `acc w`: which windows are meant, and how they stand.
///
/// Parameters: selector - text from the command line; folder - state folder.
/// Returns: `details` lines, and `instance_ids` to wait for or null when none match.
pub fn answer(selector: &str, folder: &Path) -> Value {
    let Some(selection) = parse(selector) else { return json!({"details": [], "instance_ids": null}) };
    let windows = ids::published(folder);
    let (numbers, names) = resolve(&selection, &windows);
    let snapshot = read_json(&folder.join("agent_status_snapshot.json"));
    let unknown = Row::new();
    let details: Vec<String> = numbers
        .iter()
        .map(|number| {
            let shown = windows.iter().find(|row| integer(row.get("display_id")) == Some(*number));
            let window = shown.unwrap_or(&unknown);
            describe(*number, window, &status(window, &snapshot))
        })
        .collect();
    json!({"details": details, "instance_ids": names})
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Selectors accept lists, workspace ranges and `all` only.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_selectors() {
        assert_eq!(parse(" 2, 4 "), Some(Selection::Ids(vec![2, 4])));
        assert_eq!(parse("ALL"), Some(Selection::All));
        assert_eq!(parse("ws1-8"), Some(Selection::Workspaces(1, 8)));
        for wrong in ["", "2,x", "WS8-1", "WS0-2", "WS1", "+2", "2,"] {
            assert_eq!(parse(wrong), None, "{wrong}");
        }
    }

    /// Finished, unknown and out-of-range windows are not waited for.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_working_windows() {
        let windows: Vec<Row> = serde_json::from_value(json!([
            {"instance_id": "b", "display_id": 3, "desktop": 1},
            {"instance_id": "a", "display_id": 1, "desktop": 0},
            {"instance_id": "off", "display_id": 2, "desktop": 0, "in_progress": false}
        ]))
        .expect("rows");
        let find = |selector| resolve(&parse(selector).expect("selector"), &windows);
        let names = |names: &[&str]| Some(names.iter().map(|name| name.to_string()).collect::<Vec<_>>());
        assert_eq!(find("all"), (vec![1, 3], names(&["a", "b"])));
        assert_eq!(find("WS2-2"), (vec![3], names(&["b"])));
        assert_eq!(find("WS8-8"), (vec![], None));
        assert_eq!(find("3,1"), (vec![3, 1], names(&["b", "a"])));
        assert_eq!(find("2"), (vec![2], None));
        assert_eq!(find("9"), (vec![9], None));
    }

    /// Details join the window with its snapshot row.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn describes_a_window() {
        let window: Row = serde_json::from_value(json!({"instance_id": "a", "note_id": "n", "desktop": 1})).expect("row");
        let snapshot = json!({"entries": [{"key": "n", "phase": "RUNNING", "loaded_skills": ["srp", "testing"],
            "task_time_estimate": {"status": "ready", "remaining_seconds": 60}}]});
        assert_eq!(
            describe(4, &window, &status(&window, &snapshot)),
            "id=4 instance=a note=n desktop=1 x=None y=None phase=RUNNING reason= tmux= project= \
             estimate=ready remaining_seconds=60 label= skills=srp,testing"
        );
    }
}
