//! Writes short descriptions of planned code features, with the optional description program.
//!
//! Each action is described once; the answer stays in a database shared by all programs.

use super::panel::Summary;
use super::stages::{Role, WRITE_CODE, cycles, distinct, numbered, phase_order, roles, stage_number};
use crate::window_select::index::state_dir;
use crate::workflow::{plan::Step, progress::Progress};
use rusqlite::{Connection, OptionalExtension, params};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex, PoisonError, mpsc};
use std::time::Duration;

const WRITERS: usize = 2;
const TIMEOUT: Duration = Duration::from_secs(15);
const LENGTH: usize = 64;

/// Plan, feature and digest of the action.
type Key = (String, String, String);
/// Finished descriptions; one without a value is still being written.
type Finished = Arc<Mutex<HashMap<Key, Option<String>>>>;

/// Action that needs a description.
struct Request {
    key: Key,
    action: String,
    project: PathBuf,
}

/// Descriptions for all terminals of the helper.
pub struct Summaries {
    finished: Finished,
    requests: mpsc::Sender<Request>,
}

impl Summaries {
    /// Start the writers.
    ///
    /// Parameters: none.
    /// Returns: the descriptions.
    pub fn start() -> Self {
        let (requests, waiting) = mpsc::channel::<Request>();
        let (finished, waiting) = (Finished::default(), Arc::new(Mutex::new(waiting)));
        for _ in 0..WRITERS {
            let (finished, waiting) = (Arc::clone(&finished), Arc::clone(&waiting));
            std::thread::spawn(move || {
                loop {
                    let next = waiting.lock().unwrap_or_else(PoisonError::into_inner).recv();
                    let Ok(request) = next else { break };
                    let result = cached(&state_dir().join("workflow-summary-cache.sqlite3"), &request);
                    let mut finished = finished.lock().unwrap_or_else(PoisonError::into_inner);
                    match result {
                        Ok(text) => drop(finished.insert(request.key, Some(text))),
                        // The next reading asks again.
                        Err(_) => drop(finished.remove(&request.key)),
                    }
                }
            });
        }
        Self { finished, requests }
    }

    /// Describe the code features of a plan.
    ///
    /// Parameters: self - descriptions; plan - plan file; progress - its state.
    /// Returns: one entry per feature, without text while it is being written.
    pub fn read(&self, plan: &Path, progress: &Progress) -> Vec<Summary> {
        let name = std::fs::canonicalize(plan).unwrap_or_else(|_| plan.to_path_buf()).to_string_lossy().into_owned();
        let levels = if plan.parent().and_then(Path::file_name).is_some_and(|folder| folder == "workflow") { 3 } else { 2 };
        let project = plan.ancestors().nth(levels).unwrap_or(plan).to_path_buf();
        let mut finished = self.finished.lock().unwrap_or_else(PoisonError::into_inner);
        let mut active = Vec::new();
        let result = ready(progress)
            .into_iter()
            .map(|row| {
                if let Some((repository, feature)) = row.feature.split_once('/').filter(|(a, b)| !a.is_empty() && !b.is_empty()) {
                    let _ = feature;
                    return Summary { text: format!("{repository} · {}", row.text), ..row };
                }
                let digest = Sha256::digest(row.text.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect();
                let key = (name.clone(), row.feature.clone(), digest);
                active.push(key.clone());
                let text = finished.entry(key.clone()).or_insert_with(|| {
                    let _ = self.requests.send(Request { key, action: row.text.clone(), project: project.clone() });
                    None
                });
                Summary { text: text.clone().unwrap_or_default(), ..row }
            })
            .collect();
        finished.retain(|key, text| key.0 != name || text.is_none() || active.contains(key));
        result
    }
}

/// List planned features and delegated checks that can finish during planning.
///
/// Parameters: progress - plan state.
/// Returns: feature descriptions from the implementation or a delegated inspection.
fn ready(progress: &Progress) -> Vec<Summary> {
    eprintln!("progress=<workflow>");
    let tables = &progress.tables;
    let (phases, _) = phase_order(tables);
    let status = |name: &str| tables.tasks.iter().find(|task| task.name == name).map(|task| task.status.as_str());
    let same_phases = tables.tasks.iter().map(|task| task.name.as_str()).eq(phases.iter().copied());
    let planned = status("Plan") == Some("complete");
    if progress.awaiting_update || !same_phases || status(WRITE_CODE) == Some("skipped") {
        eprintln!("[]");
        return Vec::new();
    }
    let steps: Vec<&Step> = tables.steps.iter().collect();
    let rows = numbered(&steps, WRITE_CODE);
    let first = phases.iter().position(|phase| *phase == WRITE_CODE).unwrap_or(0) + 1;
    let mut result = Vec::new();
    for (number, feature) in (first..).zip(distinct(rows.iter().map(|row| row.feature.as_str()))) {
        let own: Vec<&Step> = rows.iter().copied().filter(|row| row.feature == feature).collect();
        let repeated = cycles(&own);
        if !repeated.iter().all(|cycle| complete(cycle)) {
            eprintln!("[]");
            return Vec::new();
        }
        let Some(last) = repeated.last() else { continue };
        let kinds = roles(last);
        let work: Vec<&Step> =
            last.iter().zip(&kinds).filter(|(_, kind)| matches!(kind, Role::Code | Role::Test | Role::Debug | Role::Docs | Role::Resolver)).map(|(row, _)| *row).collect();
        let (main, actions) = if let Some(main) = work.first().filter(|row| row.status != "skipped") {
            if !planned {
                continue;
            }
            (*main, work.as_slice())
        } else {
            // Read-only workers skip implementation. Their check is the actual assignment.
            let check = last.iter().zip(&kinds).find(|(row, role)| {
                **role == Role::Tests && row.owner != "A1" && row.status != "skipped"
            });
            let Some((check, _)) = check else { continue };
            (*check, last.as_slice())
        };
        let open = actions.iter().find(|row| crate::workflow::plan::is_open(&row.status));
        result.push(Summary {
            number,
            feature: feature.into(),
            status: open.map_or("complete", |row| &row.status).into(),
            text: main.action.split_whitespace().collect::<Vec<_>>().join(" "),
        });
    }
    eprintln!("result=<feature summaries>");
    result
}

/// Tell whether a feature has all its rows.
///
/// Parameters: cycle - rows of one run through the feature.
/// Returns: true for complete resolver cycles and retained commit-ending cycles.
fn complete(cycle: &[&Step]) -> bool {
    eprintln!("cycle=<workflow>");
    let numbers: Vec<u64> = cycle.iter().filter_map(|row| stage_number(row)).filter(|number| *number != 0).collect();
    let total = numbers.len();
    let resolved = cycle.last().is_some_and(|step| crate::workflow::cycle::resolver(step));
    let result = numbers.iter().copied().eq(1..=total as u64) && (resolved || total == 3 || total > 3 && total % 3 == 1);
    eprintln!("{result}");
    result
}

/// Read a description, or claim and write it.
///
/// Parameters: database - shared file; request - action.
/// Returns: the text, empty when there is none, or why the database is unusable.
fn cached(database: &Path, request: &Request) -> rusqlite::Result<String> {
    let _ = database.parent().map(std::fs::create_dir_all);
    let shared = Connection::open(database)?;
    shared.busy_timeout(Duration::from_secs(1))?;
    shared.execute(
        "CREATE TABLE IF NOT EXISTS summaries \
         (plan TEXT, feature TEXT, revision TEXT, summary TEXT, PRIMARY KEY(plan, feature, revision))",
        [],
    )?;
    let (plan, feature, revision) = &request.key;
    let key = params![plan, feature, revision];
    if shared.execute("INSERT OR IGNORE INTO summaries VALUES (?, ?, ?, NULL)", key)? == 0 {
        let found: Option<Option<String>> =
            shared.query_row("SELECT summary FROM summaries WHERE plan=? AND feature=? AND revision=?", key, |row| row.get(0)).optional()?;
        return found.flatten().ok_or(rusqlite::Error::QueryReturnedNoRows);
    }
    let text = describe(&request.action, &request.project);
    shared.execute("UPDATE summaries SET summary=? WHERE plan=? AND feature=? AND revision=?", params![text, plan, feature, revision])?;
    Ok(text)
}

/// Ask the description program.
///
/// Parameters: action - planned action; project - repository.
/// Returns: at most 64 characters, empty when the program is off, missing or fails.
fn describe(action: &str, project: &Path) -> String {
    let choice = std::env::var("ACC_USE_EXTERNAL_KITTY_DESCRIPTION").unwrap_or_default().trim().to_lowercase();
    if ["0", "false", "no", "off"].contains(&choice.as_str()) {
        return String::new();
    }
    let mut command = Command::new("kitty-terminal-description");
    if std::env::var("OPENROUTER_API_KEY").is_ok_and(|key| !key.trim().is_empty()) {
        // The program reads the key itself.
    } else if let Some(file) = key_files().into_iter().find(|file| has_key(file)) {
        command.env("OPENROUTER_ENV_FILE", file);
    } else {
        return String::new();
    }
    command.args(["describe", "--prompt", action, "--json", "--project-path"]).arg(project);
    let answer = crate::process::output_within(&mut command, TIMEOUT).unwrap_or_default();
    let answer: serde_json::Value = serde_json::from_slice(&answer).unwrap_or_default();
    let label = answer["label"].as_str().filter(|_| answer["status"] == "ok").unwrap_or_default();
    let visible: String = label.chars().filter(|letter| !letter.is_control()).collect();
    visible.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(LENGTH).collect()
}

/// List the files that may hold the OpenRouter key.
///
/// Parameters: none; reads the environment.
/// Returns: the files, best first.
fn key_files() -> Vec<PathBuf> {
    let named = |name| std::env::var(name).ok().filter(|value| !value.trim().is_empty()).map(|value| PathBuf::from(value.trim()));
    let home = crate::state::home_dir();
    if let Some(file) = named("OPENROUTER_ENV_FILE") {
        return vec![file];
    }
    let checkout = std::env::current_exe().ok().and_then(|program| Some(program.ancestors().nth(3)?.join(".env")));
    let config = named("XDG_CONFIG_HOME").unwrap_or_else(|| home.join(".config"));
    named("ACC_OPENROUTER_ENV_FILE")
        .into_iter()
        .chain(checkout)
        .chain([home.join("projects/linux_agent_command_center/.env"), config.join("linux-kitty-terminal-description/openrouter.env")])
        .collect()
}

/// Tell whether a file sets the OpenRouter key.
///
/// Parameters: file - environment file.
/// Returns: true when its last setting is not empty.
fn has_key(file: &Path) -> bool {
    let text = std::fs::read_to_string(file).unwrap_or_default();
    let value = |line: &str| {
        let (name, value) = line.trim().split_once('=')?;
        let name = name.trim();
        let name = name.strip_prefix("export ").unwrap_or(name).trim();
        (name == "OPENROUTER_API_KEY").then(|| !value.trim().trim_matches(['"', '\'']).is_empty())
    };
    text.lines().filter_map(value).last().unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::workflow::plan::parse;

    /// Build the state of a plan with one feature.
    ///
    /// Parameters: stages - rows as number and status.
    /// Returns: the plan state.
    fn progress(stages: &[(&str, &str)]) -> Progress {
        let mut text = String::from(
            "## Tasks\n| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n| 1 | Investigate | complete | - |\n\
             | 2 | Plan | complete | - |\n| 3 | Write code | in_progress | - |\n| 4 | Write documentation | pending | - |\n\
             ## Microsteps\n| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n",
        );
        for (at, (stage, status)) in (1..).zip(stages) {
            text += &format!("| {at} | Write code | app/export | {stage} | Do  {stage} | {status} | - |\n");
        }
        Progress { tables: parse(&text), ..Progress::default() }
    }

    /// A complete feature is listed with the action of its code row.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn lists_complete_features() {
        let rows = [("3.0", "complete"), ("3.1", "complete"), ("3.2", "complete"), ("3.3", "in_progress"), ("3.4", "pending")];
        let found = ready(&progress(&rows));
        assert_eq!(found, [Summary { number: 3, feature: "app/export".into(), status: "in_progress".into(), text: "Do 3.2".into() }]);
        assert!(ready(&progress(&rows[..3])).is_empty());
        assert!(ready(&Progress { awaiting_update: true, ..progress(&rows) }).is_empty());
    }

    /// The last setting of the key counts.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finds_the_key() {
        let file = std::env::temp_dir().join(format!("acc-key-{}", std::process::id()));
        for (text, expected) in [("export OPENROUTER_API_KEY='x'", true), ("OPENROUTER_API_KEY=x\nOPENROUTER_API_KEY=''", false), ("# x", false)] {
            std::fs::write(&file, text).expect("file");
            assert_eq!(has_key(&file), expected, "{text}");
        }
        std::fs::remove_file(file).expect("clean");
    }
}
