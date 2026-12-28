//! Feature cycle roles shared by Kitty, status publication and timing.
use super::plan::Step;
use std::collections::HashSet;

/// Work done by one numbered row such as 3.2.
#[derive(Clone, Copy, Debug, Eq, Hash, PartialEq)]
pub enum Role {
    Worktree,
    Tests,
    Code,
    Test,
    Debug,
    Docs,
    Commit,
    Resolver,
}

pub const ROLES: [Role; 8] = [
    Role::Worktree,
    Role::Tests,
    Role::Code,
    Role::Test,
    Role::Debug,
    Role::Docs,
    Role::Commit,
    Role::Resolver,
];

impl Role {
    /// Name the role in the panel title.
    ///
    /// Parameters: self - role.
    /// Returns: the name.
    pub fn title(self) -> &'static str {
        eprintln!("self={self:?}");
        let result = [
            "Establish worktree",
            "Write tests",
            "Write code",
            "Run tests",
            "Debug",
            "Write documentation",
            "Commit",
            "Resolver",
        ][self as usize];
        eprintln!("{result}");
        result
    }

    /// Name the role in the stage list.
    ///
    /// Parameters: self - role; phase - its phase.
    /// Returns: the name.
    pub fn label(self, phase: &str) -> &'static str {
        eprintln!("self={self:?} phase={phase}");
        let result = if phase == "Write documentation" {
            [
                "Worktree",
                "Checks",
                "Writing",
                "Verification",
                "Corrections",
                "Docs",
                "Commit",
                "Resolver",
            ][self as usize]
        } else {
            [
                "Worktree",
                "Tests",
                "Implementation",
                "Testing",
                "Debugging",
                "Docs",
                "Commit",
                "Resolver",
            ][self as usize]
        };
        eprintln!("{result}");
        result
    }
}

/// Read the number after `3.` of a numbered row.
///
/// Parameters: step - plan row.
/// Returns: the number, or nothing for a plain row.
pub fn stage_number(step: &Step) -> Option<u64> {
    eprintln!("step=<workflow row>");
    let digits = step.stage.strip_prefix("3.").unwrap_or_default();
    let plain = !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit());
    let result = (plain && (digits == "0" || !digits.starts_with('0')))
        .then(|| digits.parse().ok())
        .flatten();
    eprintln!("{result:?}");
    result
}

/// List the numbered rows of a phase.
///
/// Parameters: steps - plan rows; phase - phase name.
/// Returns: the rows in order.
pub fn numbered<'a>(steps: &[&'a Step], phase: &str) -> Vec<&'a Step> {
    eprintln!("steps=<workflow> phase={phase}");
    let result = steps
        .iter()
        .copied()
        .filter(|step| step.phase == phase && stage_number(step).is_some())
        .collect();
    eprintln!("result=<workflow rows>");
    result
}

/// List values once, in first order.
///
/// Parameters: values - texts.
/// Returns: distinct texts.
pub fn distinct<'a>(values: impl IntoIterator<Item = &'a str>) -> Vec<&'a str> {
    eprintln!("values=<workflow keys>");
    let mut result = Vec::new();
    for value in values {
        if !result.contains(&value) {
            result.push(value);
        }
    }
    eprintln!("result=<distinct keys>");
    result
}

/// Split numbered rows where the numbers start again.
///
/// Parameters: rows - numbered rows.
/// Returns: the runs.
pub fn cycles<'a>(rows: &[&'a Step]) -> Vec<Vec<&'a Step>> {
    eprintln!("rows=<workflow>");
    let result = rows
        .chunk_by(|a, b| stage_number(a) < stage_number(b))
        .map(<[_]>::to_vec)
        .collect();
    eprintln!("result=<workflow rows>");
    result
}

/// Recognize a resolver row, including earlier attempts followed by repairs.
/// Parameters: step - parsed feature row.
/// Returns: whether the row ends an integration attempt.
pub fn resolver(step: &Step) -> bool {
    eprintln!("step=<workflow row>");
    let result = stage_number(step).is_some_and(|n| n >= 6 && n % 3 == 0)
        && step
            .action
            .split_whitespace()
            .next()
            .is_some_and(|word| word.trim_end_matches(':').eq_ignore_ascii_case("resolver"));
    eprintln!("{result}");
    result
}

/// Find the role of every numbered row.
///
/// Parameters: rows - numbered rows of one phase.
/// Returns: the roles in the order of the rows.
pub fn roles(rows: &[&Step]) -> Vec<Role> {
    eprintln!("rows=<workflow>");
    let mut result = vec![Role::Worktree; rows.len()];
    for feature in distinct(rows.iter().map(|row| row.feature.as_str())) {
        let places: Vec<usize> = (0..rows.len())
            .filter(|at| rows[*at].feature == feature)
            .collect();
        for cycle in places.chunk_by(|a, b| stage_number(rows[*a]) < stage_number(rows[*b])) {
            let number = |at: &usize| stage_number(rows[*at]).unwrap_or(0);
            let total = cycle.last().map_or(0, number);
            // Each triple after Testing is either Debug/Code/Test or Docs/Commit/Resolver.
            // A previous Resolver remains visible after more triples are appended.
            let ends: HashSet<u64> = cycle
                .iter()
                .filter(|at| resolver(rows[**at]))
                .map(number)
                .collect();
            for at in cycle {
                let n = number(at);
                let end = n.saturating_add((3 - n % 3) % 3);
                result[*at] = match n {
                    0 => Role::Worktree,
                    1 => Role::Tests,
                    2 => Role::Code,
                    3 if total != 3 => Role::Test,
                    _ if ends.contains(&end) => {
                        [Role::Resolver, Role::Docs, Role::Commit][(n % 3) as usize]
                    }
                    last if last == total && (total == 3 || total % 3 == 1) => Role::Commit,
                    other => [Role::Debug, Role::Code, Role::Test][((other - 1) % 3) as usize],
                };
            }
        }
    }
    eprintln!("{result:?}");
    result
}
