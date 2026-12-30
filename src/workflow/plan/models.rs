//! Model information reported by the orchestrator and its workers.
use super::Tables;
use crate::workflow::progress::Progress;
use regex::Regex;
use serde::Serialize;
use std::collections::HashSet;
use std::sync::LazyLock;

#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct AgentModel {
    pub agent: String,
    pub model: String,
    pub effort: String,
}

/// Accept a display owner, a short family name and an effort label.
/// Parameters: agent - A1 or assigned worker ID, model - family, effort - reasoning level.
/// Returns: true for displayable roster fields.
fn valid(agent: &str, model: &str, effort: &str) -> bool {
    eprintln!("agent=<plan field> model=<plan field> effort=<plan field>");
    let worker = agent.strip_prefix('S').is_some_and(|id| {
        !id.starts_with('0') && id.bytes().all(|b| b.is_ascii_digit()) && id.parse::<u32>().is_ok()
    });
    let result = (agent == "A1" || worker)
        && !model.is_empty()
        && model.len() <= 80
        && model
            .chars()
            .all(|c| c.is_alphanumeric() || " ._+/-".contains(c))
        && !effort.is_empty()
        && effort.len() <= 24
        && effort
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-');
    eprintln!("{result}");
    result
}

/// Extract the Codex family from a catalog ID or footer, distinguishing generic GPT labels.
/// Parameters: label - reported family, catalog ID or session display name.
/// Returns: a version-free family or None when the label does not identify a model.
fn family(label: &str) -> Option<String> {
    eprintln!("label=<model>");
    static GPT: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i-u)^gpt(?:[- ]?[0-9]+(?:[.][0-9]+)*)?(?:[- ]([a-z]+))?$").unwrap()
    });
    let result = if label.is_empty() || label.eq_ignore_ascii_case("unknown") {
        None
    } else if let Some(parts) = GPT.captures(label) {
        parts.get(1).map(|name| {
            let mut word = name.as_str().to_ascii_lowercase();
            word[..1].make_ascii_uppercase();
            word
        })
    } else {
        Some(label.to_owned())
    };
    eprintln!("result=<identified={}>", result.is_some());
    result
}

impl AgentModel {
    /// Apply confirmed fields independently so partial reports preserve launch information.
    /// Parameters: self - existing roster entry, model - newer model label, effort - newer effort.
    /// Returns: None.
    fn update(&mut self, model: &str, effort: &str) {
        eprintln!("self=<roster> model=<model> effort=<tier>");
        if let Some(name) = family(model).filter(|name| valid(&self.agent, name, &self.effort)) {
            self.model = name;
        }
        if !effort.eq_ignore_ascii_case("unknown") && valid(&self.agent, &self.model, effort) {
            self.effort = effort.to_owned();
        }
        eprintln!("None");
    }
}

/// Merge a worker's own report only into its assigned entry.
/// Parameters: tables - parent plan, report - worker settings from its own file.
/// Returns: None.
pub(super) fn merge_worker(tables: &mut Tables, report: AgentModel) {
    eprintln!("tables=<workflow> report=<model>");
    tables
        .models
        .entry(report.agent.clone())
        .and_modify(|saved| saved.update(&report.model, &report.effort))
        .or_insert(report);
    eprintln!("None");
}

/// Parse one bullet in the Agent models section, ignoring incomplete writes.
/// Parameters: line - trimmed Markdown line inside the roster.
/// Returns: a validated entry, or None for malformed data.
pub(super) fn entry(line: &str) -> Option<AgentModel> {
    eprintln!("line=<private plan>");
    let result = line.strip_prefix("- ").and_then(|row| {
        let mut fields = row.split('|').map(str::trim);
        let (agent, model, effort) = (fields.next()?, fields.next()?, fields.next()?);
        (fields.next().is_none() && valid(agent, model, effort)).then(|| AgentModel {
            agent: agent.into(),
            model: family(model).unwrap_or_else(|| model.to_owned()),
            effort: effort.into(),
        })
    });
    eprintln!("result=<model present={}>", result.is_some());
    result
}

/// Identify live workers once per owner, regardless of how many features they hold.
/// Parameters: tables - reconciled plan and worker steps.
/// Returns: distinct active worker IDs for counts and roster visibility.
pub(super) fn active_workers(tables: &Tables) -> HashSet<&str> {
    eprintln!("tables=<workflow>");
    let result: HashSet<_> = tables
        .steps
        .iter()
        .filter(|s| s.owner != "A1" && s.status == "in_progress")
        .map(|s| s.owner.as_str())
        .collect();
    eprintln!("result=<{} active workers>", result.len());
    result
}

impl Progress {
    /// Use the owning Codex session for A1, leaving other harnesses and legacy plans intact.
    /// Parameters: self - parsed plan, kind - harness, model - session label, effort - session tier.
    /// Returns: None.
    pub(crate) fn observe_parent(&mut self, kind: &str, model: &str, effort: &str) {
        eprintln!("self=<workflow> kind={kind} model=<model> effort=<tier>");
        if kind == "codex" {
            if let Some(parent) = self.tables.models.get_mut("A1") {
                parent.update(model, effort);
            }
        }
        eprintln!("None");
    }

    /// Select the same live roster for the status publisher and both terminal views.
    /// Parameters: self - measured workflow after delegated steps and Resolver handoff.
    /// Returns: parent first, then active workers in launch order, empty on legacy or closed plans.
    pub fn active_models(&self) -> Vec<&AgentModel> {
        eprintln!("self=<workflow>");
        let models = &self.tables.models;
        let mut result = Vec::new();
        if !models.is_empty()
            && self.ended.is_empty()
            && !self.task_pending
            && self
                .tables
                .tasks
                .iter()
                .any(|task| task.status == "in_progress")
        {
            let owners = active_workers(&self.tables);
            result.extend(
                models
                    .values()
                    .filter(|m| m.agent == "A1" || owners.contains(m.agent.as_str())),
            );
            result.sort_by(|a, b| {
                a.agent
                    .len()
                    .cmp(&b.agent.len())
                    .then(a.agent.cmp(&b.agent))
            });
        }
        eprintln!("result=<{} agent models>", result.len());
        result
    }
}
