//! Parallel makespan scheduling across parent and subagent workflow lanes.

use crate::monitor_trace as eprintln;
use super::pace::sum;
use super::Action;
use std::collections::{BTreeMap, HashMap, HashSet};

/// Parent agent lane identifier.
pub const PARENT_AGENT: &str = "A1";

/// Tell whether an action is an integration Resolver step owned by the parent.
///
/// Parameters: action - workflow action.
/// Returns: true for code or documentation Resolver steps.
pub fn is_resolver(action: &Action) -> bool {
    matches!(action.owner.as_str(), "Write code/resolver" | "Write documentation/resolver")
}

/// Tell whether an action belongs to a pre-code setup phase that runs before parallel work.
///
/// Parameters: action - workflow action.
/// Returns: true for Investigate, Plan, or Establish worktree rows.
pub fn is_pre_code(action: &Action) -> bool {
    matches!(action.owner.as_str(), "Investigate" | "Plan" | "Establish worktree")
}

/// Tell whether an action is a closing standalone documentation step after feature cycles.
///
/// Parameters: action - workflow action.
/// Returns: true for non-feature Write documentation rows.
pub fn is_post_code(action: &Action) -> bool {
    action.owner == "Write documentation" && (action.feature.is_empty() || action.feature == "-")
}

/// Normalize an action's executing agent lane, defaulting empty values to the parent.
///
/// Parameters: action - workflow action.
/// Returns: the non-empty agent identifier (`A1`, `S1`, ...).
pub fn agent_name(action: &Action) -> &str {
    if action.agent.is_empty() {
        PARENT_AGENT
    } else {
        action.agent.as_str()
    }
}

/// Count distinct non-parent worker lanes with at least one open action.
///
/// Parameters: actions - plan actions.
/// Returns: count of distinct open subagent lanes.
pub fn open_worker_lanes(actions: &[Action]) -> usize {
    eprintln!("actions={}", actions.len());
    let lanes: HashSet<&str> = actions
        .iter()
        .filter(|action| action.is_open() && agent_name(action) != PARENT_AGENT)
        .map(agent_name)
        .collect();
    let result = lanes.len();
    eprintln!("result={result}");
    result
}

/// Compute how many runtime-reported subagents are not yet represented by explicit worker plans.
///
/// Parameters: actions - plan actions; reported - live subagents reported by the runtime.
/// Returns: extra virtual worker count, zero when explicit plans already account for them.
pub fn extra_subagents(actions: &[Action], reported: usize) -> usize {
    eprintln!("actions={} reported={reported}", actions.len());
    let result = reported.saturating_sub(open_worker_lanes(actions));
    eprintln!("result={result}");
    result
}

/// Tell whether any parallelism applies to the plan's open actions.
///
/// Parameters: actions - plan actions; reported_subagents - live subagents reported by the runtime.
/// Returns: true when multiple lanes or unrepresented active subagents are present.
pub fn has_parallel_agents(actions: &[Action], reported_subagents: usize) -> bool {
    eprintln!("actions={} reported_subagents={reported_subagents}", actions.len());
    let has_worker = actions.iter().any(|action| agent_name(action) != PARENT_AGENT);
    let result = has_worker || extra_subagents(actions, reported_subagents) > 0;
    eprintln!("result={result}");
    result
}

/// Assign effective executing lanes, mapping unrepresented runtime subagents onto open parent features.
///
/// Virtual lanes never split a single feature across agents and always keep Resolver steps on `A1`.
///
/// Parameters: actions - actions being scheduled; extra - runtime subagents lacking explicit worker plans.
/// Returns: one effective agent identifier per action in the same order.
pub fn effective_agents(actions: &[&Action], extra: usize) -> Vec<String> {
    eprintln!("actions={} extra={extra}", actions.len());
    let mut assigned: Vec<String> = actions.iter().map(|action| agent_name(action).to_string()).collect();
    if extra == 0 {
        eprintln!("assigned={}", assigned.len());
        return assigned;
    }
    let mut explicit_workers: HashSet<&str> = HashSet::new();
    let mut delegated_features: HashSet<&str> = HashSet::new();
    let mut in_progress_features: HashSet<&str> = HashSet::new();
    let mut candidate_order: Vec<&str> = Vec::new();
    for action in actions {
        let lane = agent_name(action);
        if lane != PARENT_AGENT {
            explicit_workers.insert(lane);
            if !action.feature.is_empty() && action.feature != "-" {
                delegated_features.insert(action.feature.as_str());
            }
        }
        if action.status == "in_progress" && !action.feature.is_empty() && action.feature != "-" {
            in_progress_features.insert(action.feature.as_str());
        }
        if !is_pre_code(action)
            && !is_post_code(action)
            && !is_resolver(action)
            && !action.feature.is_empty()
            && action.feature != "-"
            && !candidate_order.contains(&action.feature.as_str())
        {
            candidate_order.push(action.feature.as_str());
        }
    }
    let candidates: Vec<&str> = candidate_order
        .into_iter()
        .filter(|feature| !delegated_features.contains(feature))
        .collect();
    // Never manufacture parallel speedup on a single-feature plan with no other busy lanes.
    if explicit_workers.len() + candidates.len() < 2 {
        eprintln!("assigned={}", assigned.len());
        return assigned;
    }
    // Prefer delegating pending features first so an in-progress parent feature stays on A1.
    let mut ordered: Vec<&str> = candidates
        .iter()
        .copied()
        .filter(|feature| !in_progress_features.contains(feature))
        .collect();
    ordered.extend(candidates.iter().copied().filter(|feature| in_progress_features.contains(feature)));
    let max_virtual = extra.min(ordered.len());
    let virtual_map: HashMap<&str, String> = ordered
        .into_iter()
        .take(max_virtual)
        .enumerate()
        .map(|(index, feature)| (feature, format!("V{}", index + 1)))
        .collect();
    for (index, action) in actions.iter().enumerate() {
        if !is_pre_code(action) && !is_post_code(action) && !is_resolver(action) {
            if let Some(worker) = virtual_map.get(action.feature.as_str()) {
                assigned[index] = worker.clone();
            }
        }
    }
    eprintln!("assigned={}", assigned.len());
    assigned
}

/// Compute the optimal wall-clock makespan across parent and subagent lanes.
///
/// Pre-code setup runs first on `A1`. Feature work runs concurrently across `S1..Sk` and `A1`,
/// with parent integration (`Resolver` or other `A1` actions for a delegated feature) gated until
/// that feature's worker actions finish (scheduled by earliest release time). Closing standalone
/// documentation runs last on `A1`. When every action runs on `A1`, this equals exact sequential sum.
///
/// Parameters: items - actions paired with their individual durations; effective - lane per action.
/// Returns: total wall-clock makespan in seconds.
pub fn makespan(items: &[(&Action, f64)], effective: &[String]) -> f64 {
    eprintln!("items={} effective={}", items.len(), effective.len());
    if items.is_empty() {
        eprintln!("0.0");
        return 0.0;
    }
    if effective.iter().all(|lane| lane == PARENT_AGENT) {
        let result = sum(items.iter().map(|(_, seconds)| *seconds));
        eprintln!("{result}");
        return result;
    }
    let pre = sum(items.iter().filter(|(action, _)| is_pre_code(action)).map(|(_, seconds)| *seconds));
    let mut worker_lanes: BTreeMap<&str, Vec<(&Action, f64)>> = BTreeMap::new();
    let mut parent_body: Vec<(&Action, f64)> = Vec::new();
    let mut post_durations: Vec<f64> = Vec::new();
    for ((action, seconds), lane) in items.iter().zip(effective.iter()) {
        if is_pre_code(action) {
            continue;
        }
        if is_post_code(action) {
            post_durations.push(*seconds);
        } else if lane == PARENT_AGENT {
            parent_body.push((*action, *seconds));
        } else {
            worker_lanes.entry(lane.as_str()).or_default().push((*action, *seconds));
        }
    }
    let mut feature_ready: HashMap<&str, f64> = HashMap::new();
    let mut worker_end = pre;
    for lane_items in worker_lanes.values() {
        let mut cursor = pre;
        for (action, seconds) in lane_items {
            cursor += *seconds;
            if !action.feature.is_empty() && action.feature != "-" {
                let entry = feature_ready.entry(action.feature.as_str()).or_insert(pre);
                if cursor > *entry {
                    *entry = cursor;
                }
            }
        }
        if cursor > worker_end {
            worker_end = cursor;
        }
    }
    let mut ready_durations = Vec::new();
    let mut gated: Vec<(f64, usize, f64)> = Vec::new();
    for (order, (action, seconds)) in parent_body.into_iter().enumerate() {
        if let Some(&ready_at) = feature_ready.get(action.feature.as_str()) {
            gated.push((ready_at, order, seconds));
        } else {
            ready_durations.push(seconds);
        }
    }
    let mut parent_cursor = pre + sum(ready_durations);
    gated.sort_by(|a, b| a.0.total_cmp(&b.0).then_with(|| a.1.cmp(&b.1)));
    for (ready_at, _, seconds) in gated {
        parent_cursor = parent_cursor.max(ready_at) + seconds;
    }
    let result = parent_cursor.max(worker_end) + sum(post_durations);
    eprintln!("{result}");
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::eprintln;

    /// Build a test action with explicit owner, feature, status and agent.
    ///
    /// Parameters: owner - stage bucket; feature - feature key; status - step status; agent - lane id.
    /// Returns: the action.
    fn action(owner: &str, feature: &str, status: &str, agent: &str) -> Action {
        eprintln!("owner={owner} feature={feature} status={status} agent={agent}");
        let result = Action {
            step: Some(1),
            owner: owner.into(),
            feature: feature.into(),
            status: status.into(),
            agent: agent.into(),
        };
        eprintln!("result=<action>");
        result
    }

    /// Parallel subagents overlap worker steps while parent Resolvers serialize after worker completion.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn parallel_lanes_overlap_and_gate_parent_resolvers() {
        eprintln!("parameters=none");
        let actions = [
            action("Write code/3.2", "api/a", "in_progress", "S1"),
            action("Write code/resolver", "api/a", "pending", "A1"),
            action("Write code/3.2", "web/b", "in_progress", "S2"),
            action("Write code/resolver", "web/b", "pending", "A1"),
        ];
        let items: Vec<(&Action, f64)> = vec![
            (&actions[0], 300.0),
            (&actions[1], 60.0),
            (&actions[2], 120.0),
            (&actions[3], 60.0),
        ];
        let lanes = effective_agents(&actions.iter().collect::<Vec<_>>(), 0);
        // S2 finishes at 120 -> A1 runs web/b Resolver during [120, 180] while S1 runs [0, 300].
        // S1 finishes at 300 -> A1 runs api/a Resolver during [300, 360].
        assert_eq!(makespan(&items, &lanes), 360.0);
        eprintln!("None");
    }

    /// Single-agent plans reduce identically to sequential sums and ignore virtual subagents on one feature.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn single_feature_does_not_manufacture_parallel_speedup() {
        eprintln!("parameters=none");
        let actions = [
            action("Write code/3.1", "solo/a", "in_progress", "A1"),
            action("Write code/3.2", "solo/a", "pending", "A1"),
            action("Write code/resolver", "solo/a", "pending", "A1"),
        ];
        let refs: Vec<&Action> = actions.iter().collect();
        let lanes = effective_agents(&refs, 2);
        let items: Vec<(&Action, f64)> = vec![(&actions[0], 30.0), (&actions[1], 300.0), (&actions[2], 60.0)];
        assert_eq!(makespan(&items, &lanes), 390.0);
        eprintln!("None");
    }
}
