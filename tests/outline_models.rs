//! Exercise the model roster through the same file reader used by the terminal and status publisher.
use acc_tools::{
    outline::panel::Panel,
    workflow::{now_ns, progress},
};
use serde_json::json;
use std::fs;

/// Check worker precedence, active ownership, fallback, isolation and handoff.
/// Parameters: none.
/// Returns: None.
#[test]
fn active_models_follow_their_plans() {
    eprintln!("parameters=none");
    let dir = std::env::temp_dir().join(format!("acc-models-{}-{}", std::process::id(), now_ns()));
    let agents = dir.join("session.agents");
    fs::create_dir_all(&agents).unwrap();
    let plan = dir.join("session.md");
    let read = || Panel {
        progress: progress::read(&plan),
        ..Panel::default()
    };
    let tasks = "## Tasks\n| 1 | Investigate | complete | - |\n| 2 | Plan | complete | - |\n| 3 | Write code | in_progress | - |\n";
    let steps = "## Microsteps\n| 1 | Write code | app/edit | 3.6 | Resolver | pending | - |\n";
    let roster = "## Agent models\n- A1 | Astra | medium\n- S2 | Sol | low\n- S10 | Flash-Lite | low\n- S3 | Obsolete | low\n";
    let worker = "## Microsteps\n| 1 | Write code | app/edit | 3.2 | Insert | in_progress | - |\n";
    let report = agents.join("S2-edit.md");
    fs::write(&plan, format!("{tasks}{steps}{roster}")).unwrap();
    fs::write(
        &report,
        format!("{worker}## Agent models\n- S2 | Luna | low\n- A1 | Spoof | high\n"),
    )
    .unwrap();
    fs::write(
        agents.join("S10-scan.md"),
        worker.replace("app/edit", "app/scan"),
    )
    .unwrap();
    let panel = read();
    for details in [true, false] {
        let text = panel.text(details);
        let mut lines = text.lines();
        assert!(lines.next().unwrap().contains("Write code"));
        assert_eq!(
            lines.next(),
            Some("A1 Astra medium · S2 Luna low · S10 Flash-Lite low")
        );
        assert!(!text.contains("Obsolete"));
    }
    let payload = panel.progress.payload();
    assert_eq!(payload["active_subagents"], 2);
    assert_eq!(
        payload["agent_models"],
        json!([
            {"agent":"A1","model":"Astra","effort":"medium"},
            {"agent":"S2","model":"Luna","effort":"low"},
            {"agent":"S10","model":"Flash-Lite","effort":"low"}
        ])
    );
    fs::write(
        &report,
        format!("{worker}## Agent models\n- S2 | Sonnet | low\n"),
    )
    .unwrap();
    assert!(read().text(false).contains("S2 Sonnet low"));
    fs::write(
        &plan,
        format!("{tasks}{}{roster}", steps.replace("pending", "in_progress")),
    )
    .unwrap();
    assert!(!read().text(true).contains("S2"));
    fs::write(
        agents.join("S10-scan.md"),
        worker.replace("in_progress", "complete"),
    )
    .unwrap();
    assert_eq!(read().text(false).lines().nth(1), Some("A1 Astra medium"));
    let other = dir.join("second.md");
    fs::write(&other, tasks).unwrap();
    assert!(progress::read(&other)
        .payload()
        .get("agent_models")
        .is_none());
    fs::remove_dir_all(dir).unwrap();
    eprintln!("None");
}

/// Check the common metadata contract for all five harness families and legacy plans.
/// Parameters: none.
/// Returns: None.
#[test]
fn model_labels_are_scoped_to_the_roster() {
    eprintln!("parameters=none");
    let tasks = "## Tasks\n| 1 | Investigate | in_progress | - |\n";
    let render = |s: &str| {
        let mut panel = Panel::default();
        panel.progress.tables = acc_tools::workflow::plan::parse(s);
        panel.text(false)
    };
    let legacy = render(tasks);
    for model in [
        "Luna",
        "Haiku",
        "Flash-Lite",
        "Mistral Nano",
        "DeepSeek Flash",
        "unknown",
    ] {
        let text = render(&format!("{tasks}## Agent models\n- A1 | {model} | low\n"));
        assert_eq!(text, format!("{legacy}\nA1 {model} low"));
    }
    let compact = "## Agent models\n- A1 | Pro | high\n## Tasks\n| Task | Status | Evidence |\n| Investigate | in_progress | - |";
    assert!(render(compact).ends_with("\nA1 Pro high"));
    for bad in [
        "- A1 | | low",
        "- A1 | private | text | low",
        "- A1 | bad\x1b | high",
        "- S0 | Luna | low",
    ] {
        assert_eq!(
            render(&format!(
                "{tasks}## Agent models\n{bad}\n## Goal\n- A1 | leak | low"
            )),
            legacy
        );
    }
    assert_eq!(
        render(&format!(
            "{}## Agent models\n- A1 | Luna | low",
            tasks.replace("in_progress", "complete")
        )),
        "Complete"
    );
    eprintln!("None");
}

/// Resolve live settings by session and keep confirmed worker fields through partial reports.
/// Parameters: none.
/// Returns: None.
#[test]
fn session_settings_and_worker_reports_are_independent() {
    eprintln!("parameters=none");
    let dir = std::env::temp_dir().join(format!("acc-live-{}-{}", std::process::id(), now_ns()));
    let agents = dir.join("workflow/session.agents");
    fs::create_dir_all(&agents).unwrap();
    let plan = dir.join("workflow/session.md");
    let content = "## Tasks\n| 1 | Write code | in_progress | - |\n## Agent models\n- A1 | GPT-6 | unknown\n- S1 | Luna | low\n";
    fs::write(&plan, content).unwrap();
    let worker = "## Microsteps\n| 1 | Write code | app/edit | 3.2 | Insert | in_progress | - |\n";
    for (model, effort, report, wanted) in [
        (
            "GPT-6.3 Astra",
            "high",
            "GPT-6 | unknown",
            "A1 Astra high · S1 Luna low",
        ),
        (
            "gpt-6.4-sol",
            "medium",
            "GPT-6.3-Astra | high",
            "A1 Sol medium · S1 Astra high",
        ),
        (
            "GPT-6.3 Astra",
            "",
            "unknown | medium",
            "A1 Astra unknown · S1 Luna medium",
        ),
        (
            "unknown",
            "unknown",
            "gpt-6-luna | low",
            "A1 GPT-6 unknown · S1 Luna low",
        ),
    ] {
        fs::write(
            agents.join("S1-edit.md"),
            format!("{worker}## Agent models\n- S1 | {report}\n"),
        )
        .unwrap();
        let publication = json!({"providers":[{"agents":[
            {"session_id":"other","kind":"codex","model":"GPT-6 Luna","reasoning_effort":"low"},
            {"session_id":"session","kind":"codex","model":model,"reasoning_effort":effort}
        ]}]});
        fs::write(dir.join("model_status_bar.json"), publication.to_string()).unwrap();
        let output = std::process::Command::new(env!("CARGO_BIN_EXE_acc-outline-helper"))
            .arg("--panel")
            .arg(&plan)
            .env("ACC_STATE_DIR", &dir)
            .env("ACC_USE_EXTERNAL_KITTY_DESCRIPTION", "0")
            .output()
            .unwrap();
        assert!(output.status.success());
        let shown: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
        for key in ["title", "text"] {
            assert_eq!(
                shown[key].as_str().unwrap().lines().nth(1),
                Some(wanted),
                "{model} {report}"
            );
        }
    }
    assert_eq!(fs::read_to_string(plan).unwrap(), content);
    fs::remove_dir_all(dir).unwrap();
    eprintln!("None");
}
