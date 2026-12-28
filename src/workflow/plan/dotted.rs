//! Some seven-column plans put the stage number in Step and its name in Stage.
use super::{is_code_stage, step, Step, CYCLE_PHASES};
use crate::workflow::cycle;
use std::collections::HashSet;

/// Recognize the phase and stage pair before assigning a local step number.
/// Parameters: row - decoded cells of a possible alternate microstep.
/// Returns: true for a named setup action or a matching numbered feature stage.
fn recognized(row: &[String]) -> bool {
    eprintln!("row=<private cells>");
    let result = match row {
        [id, phase, _, name, _, _, _] => {
            let setup = match phase.as_str() {
                "Investigate" => id.strip_prefix("1."),
                "Plan" => id.strip_prefix("2."),
                _ => None,
            };
            if let Some(digits) = setup {
                phase == name && !digits.is_empty() && digits.bytes().all(|c| c.is_ascii_digit())
            } else if CYCLE_PHASES.contains(&phase.as_str()) && is_code_stage(id) {
                match (id[2..].parse::<u64>(), name.as_str()) {
                    (Ok(0), "Worktree") | (Ok(1), "Checks") | (Ok(2), "Code") => true,
                    (Ok(n), "Testing") => n >= 3 && n % 3 == 0,
                    (Ok(n), "Debug" | "Docs") => n >= 4 && n % 3 == 1,
                    (Ok(n), "Code" | "Commit") => n >= 5 && n % 3 == 2,
                    (Ok(n), "Resolver") => n >= 6 && n % 3 == 0,
                    _ => false,
                }
            } else {
                false
            }
        }
        _ => false,
    };
    eprintln!("{result}");
    result
}

/// Preserve canonical IDs, assigning unused integers to dotted rows in file order.
/// Parameters: rows - decoded microstep rows, including headings and malformed rows.
/// Returns: validated actions with unique IDs, retaining separate features at the same stage.
pub(super) fn read(rows: Vec<Vec<String>>) -> Vec<Step> {
    eprintln!("rows=<private plan>");
    let reserved: HashSet<u64> = rows
        .iter()
        .filter_map(|row| row.first()?.parse().ok())
        .collect();
    let mut seen = HashSet::new();
    let mut dotted = HashSet::new();
    let mut result = Vec::new();
    let mut next = 1;
    for mut row in rows {
        if recognized(&row) {
            while reserved.contains(&next) {
                next += 1;
            }
            let id = std::mem::replace(&mut row[0], next.to_string());
            let named_resolver = row[3] == "Resolver";
            row[3] = if CYCLE_PHASES.contains(&row[1].as_str()) {
                id.clone()
            } else {
                "-".into()
            };
            let Some(mut item) = step(&row) else { continue };
            if !dotted.insert((item.phase.clone(), item.feature.clone(), id)) {
                continue;
            }
            // The existing role readers recognize integration by the first action word.
            if named_resolver && !cycle::resolver(&item) {
                item.action = format!("Resolver: {}", item.action);
            }
            result.push(item);
            next += 1;
        } else if let Some(item) = step(&row).filter(|item| seen.insert(item.number)) {
            result.push(item);
        }
    }
    eprintln!("result=<{} actions>", result.len());
    result
}
