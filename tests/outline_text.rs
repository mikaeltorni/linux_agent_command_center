//! Checks the texts and colors of terminal outlines against a table of known results.
//!
//! The table was recorded from the former Python implementation. Each line holds one case and its result.

use acc_tools::outline::{glow, label, panel::*};
use acc_tools::workflow::{plan, progress::Progress};
use serde_json::{Value, json};

/// Read a text.
///
/// Parameters: value - JSON text.
/// Returns: the text.
fn text(value: &Value) -> String {
    value.as_str().expect("text").into()
}

/// Read a list.
///
/// Parameters: value - JSON list; read - reader of one item.
/// Returns: the items.
fn list<T>(value: &Value, read: impl Fn(&Value) -> T) -> Vec<T> {
    value.as_array().expect("list").iter().map(read).collect()
}

/// Draw a workflow panel.
///
/// Parameters: case - table entry.
/// Returns: long text, title and bar.
fn panel(case: &Value) -> Value {
    eprintln!("case=<panel fixture>");
    let step = |row: &Value| plan::Step {
        owner: "A1".into(),
        number: row[0].as_u64().expect("number"),
        phase: text(&row[1]),
        action: text(&row[2]),
        status: text(&row[3]),
        evidence: text(&row[4]),
        feature: text(&row[5]),
        stage: text(&row[6]),
    };
    let progress = Progress {
        tables: plan::Tables {
            tasks: list(&case["tasks"], |row| plan::Task { name: text(&row[0]), status: text(&row[1]) }),
            steps: list(&case["steps"], step),
            ..plan::Tables::default()
        },
        awaiting_update: case["await"] == true,
        ended: text(&case["ended"]),
        unreported: list(&case["unrep"], text),
        skip_reason: "why it ended".into(),
        mode: text(&case["mode"]),
        state: text(&case["state"]),
        task_pending: case["pending"] == true,
        checkpoint_due: case["due"] == true,
    };
    let summary = |row: &Value| Summary {
        number: row[0].as_u64().expect("number") as usize,
        feature: text(&row[1]),
        status: text(&row[2]),
        text: text(&row[3]),
    };
    let panel = Panel {
        progress,
        estimate: text(&case["est"]),
        summaries: list(&case["sums"], summary),
        forecasts: case["fore"].as_object().expect("forecasts").iter().map(|(name, value)| (name.clone(), text(value))).collect(),
        skills: list(&case["skills"], text),
    };
    let result = json!([panel.text(true), panel.text(false), panel.bar(case["w"].as_i64().expect("width") as i32, number(&case["now"]))]);
    eprintln!("result=<panel>");
    result
}

/// Read a number.
///
/// Parameters: value - JSON number.
/// Returns: the number.
fn number(value: &Value) -> f64 {
    value.as_f64().expect("number")
}

/// Every case still has its known result.
///
/// Parameters: none.
/// Returns: None.
#[test]
fn matches_the_known_results() {
    let mut cases = 0;
    for line in include_str!("fixtures/outline_text.jsonl").lines() {
        let row: Value = serde_json::from_str(line).expect("table row");
        let case = &row[0];
        let whole = |name: &str| case[name].as_i64().expect("whole number");
        let result = match case["op"].as_str().expect("kind") {
            "panel" => panel(case),
            "banner" => {
                let (prefix, fallback) = (text(&case["prefix"]), text(&case["fallback"]));
                let banner = label::Banner { prefix, deadline: whole("deadline"), color: [0; 3], preferred: false, fallback };
                json!([banner.text(number(&case["now"])), banner.background(), banner.cycles()])
            }
            "age" => {
                let mode = match case["mode"].as_str().expect("mode") {
                    "run" => label::Mode::Run,
                    "wait" => label::Mode::Wait,
                    "pause" => label::Mode::Pause,
                    _ => label::Mode::Ago,
                };
                let age = label::Age {
                    since: whole("since"),
                    color: [0; 3],
                    mode,
                    behind: whole("behind"),
                    unpushed: whole("unpushed"),
                    estimate: text(&case["est"]),
                    launch: String::new(),
                    native_start: 0,
                };
                json!([age.text(number(&case["now"]))])
            }
            _ => json!([glow::profile(number(&case["o"]), 4), glow::typing_dots(number(&case["o"]) * 50.0)]),
        };
        assert_eq!(result, row[1], "{case}");
        cases += 1;
    }
    assert!(cases > 90);
}
