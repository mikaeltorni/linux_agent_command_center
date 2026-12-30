//! Model information reported by the orchestrator and its workers.
use super::Tables;
use crate::workflow::progress::Progress;
use serde::Serialize;
use std::collections::HashSet;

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
            model: model.into(),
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
