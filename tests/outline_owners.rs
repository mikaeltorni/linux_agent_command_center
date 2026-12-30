//! Inspect Kitty's painted step positions with the same plan the tracker reads.
use acc_tools::{outline::panel::Panel, workflow::plan};

/// Check label placement and the active pulse in a narrow strip.
/// Parameters: none.
/// Returns: None.
#[test]
fn active_step() {
    eprintln!("parameters=none");
    let mut panel = Panel::default();
    panel.progress.tables = plan::parse("## Tasks\n| 1 | Plan | in_progress | - |\n");
    assert_eq!(panel.owners(120), vec![(60, "A1".to_string())]);
    assert_ne!(panel.bar(120, 0.0), panel.bar(120, 1.5));
    panel.progress.tables.tasks[0].status = "complete".into();
    assert!(panel.owners(120).is_empty());
    eprintln!("None");
}

/// Check that Antigravity's last named step owns the flashing section in Kitty.
/// Parameters: none.
/// Returns: None.
#[test]
fn dotted_resolver_pulse() {
    eprintln!("parameters=none");
    let mut panel = Panel::default();
    let mut plan = String::from(
        "## Tasks\n| 1 | Investigate | complete | - |\n| 2 | Plan | complete | - |\n\
         | 3 | Write code | in_progress | - |\n## Microsteps\n",
    );
    let names = ["Worktree", "Checks", "Code", "Testing", "Docs", "Commit", "Resolver"];
    for (index, name) in names.iter().enumerate() {
        let state = if *name == "Resolver" { "in_progress" } else { "complete" };
        plan.push_str(&format!("| 3.{index} | Write code | patch | {name} | Work | {state} | - |\n"));
    }
    panel.progress.tables = plan::parse(&plan);
    let bright = panel.bar(496, 0.0);
    let dim = panel.bar(496, 1.5);
    assert_eq!(bright.len(), 9);
    assert_eq!(bright[..8], dim[..8]);
    assert_ne!(bright[8].2, dim[8].2);
    let (left, width, _) = bright[8];
    assert_eq!(panel.owners(496), vec![(left + width / 2, "A1".into())]);
    eprintln!("None");
}

/// Paint the worker's actual check while skipped actions and unfinished peers stay dim.
/// Parameters: none.
/// Returns: None.
#[test]
fn delegated_checks_keep_their_own_colors() {
    eprintln!("parameters=none");
    let dir = std::env::temp_dir().join(format!("acc-checks-{}-{}", std::process::id(), acc_tools::workflow::now_ns()));
    let agents = dir.join("session.agents");
    std::fs::create_dir_all(&agents).unwrap();
    let plan = dir.join("session.md");
    std::fs::write(&plan, "## Tasks\n| 1 | Investigate | complete | - |\n| 2 | Plan | in_progress | - |\n\
        | 3 | Write code | skipped | Read-only |\n").unwrap();
    std::fs::write(agents.join("S1-review.md"), "## Microsteps\n\
        | 1 | Write code | app/first | 3.1 | Inspect | complete | - |\n\
        | 2 | Write code | app/first | 3.2 | Edit | skipped | - |\n\
        | 3 | Write code | app/second | 3.1 | Inspect | pending | - |\n\
        | 4 | Write code | app/third | 3.1 | Inspect | skipped | - |\n").unwrap();
    let panel = Panel { progress: acc_tools::workflow::progress::read(&plan), ..Panel::default() };
    let bar = panel.bar(600, 0.0);
    assert_eq!(bar.len(), 6);
    assert_eq!(bar[2].2, [55, 211, 190]);
    assert!(bar[3..].iter().all(|span| span.2 == [32, 87, 82]));
    assert_eq!(panel.progress.payload()["segments"][3]["status"], "pending");
    std::fs::remove_dir_all(dir).unwrap();
    eprintln!("None");
}
