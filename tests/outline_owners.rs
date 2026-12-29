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
