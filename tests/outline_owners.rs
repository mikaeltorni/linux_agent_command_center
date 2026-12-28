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
