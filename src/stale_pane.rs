//! Decisions for tracked tmux sessions and one-shot blocked-run announcements.

use serde::Deserialize;
use serde_json::{json, Value};
mod transition;
use std::collections::{BTreeMap, BTreeSet};

const INTERRUPTED: &str = "INTERRUPTED";
const STOPPED: &str = "STOPPED";

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Query {
    Starts {
        output: String,
    },
    Names {
        names: Vec<String>,
        live: Option<BTreeSet<String>>,
    },
    Owners {
        entries: Vec<(String, bool)>,
    },
    Ends {
        contexts: Vec<(String, String, String, String, Option<i64>)>,
    },
    Speech {
        model: String,
        project: String,
        reason: String,
        phase: String,
    },
    Reason {
        phase: String,
        reason: String,
        times: Vec<Option<String>>,
    },
    Key {
        token: String,
        reason: String,
    },
    Resumed {
        start: Option<i64>,
        end: Option<i64>,
    },
    Observe(Observation),
    Recover {
        phase: String,
        protected: bool,
    },
    Targets {
        live: Vec<String>,
        registry: Vec<(String, String)>,
        tokens: BTreeMap<String, String>,
    },
    Tick(transition::Tick),
    Recovery {
        records: Vec<(String, String, String, Vec<Option<String>>)>,
        protected: BTreeSet<String>,
    },
}

/// Parse tmux's creation inventory, discarding malformed or unrelated rows.
/// Parameters: output - tab-separated session names and creation epochs.
/// Returns: ACC session names with positive whole-second epochs in input order.
fn starts(output: &str) -> Vec<(&str, i64)> {
    eprintln!("output=<redacted>");
    let result: Vec<_> = output
        .lines()
        .filter_map(|line| {
            let (name, raw) = line.split_once('\t')?;
            let name = name.trim();
            let epoch = raw.trim().parse::<f64>().ok()? as i64;
            (name.starts_with("acc-") && epoch > 0 && epoch <= 253402300799)
                .then_some((name, epoch))
        })
        .collect();
    eprintln!("sessions={}", result.len());
    result
}

/// Select the first tracked lifecycle owner over any discovered fallback.
/// Parameters: entries - ordered feature keys and discovery flags.
/// Returns: feature keys mapped to input positions.
fn owners(entries: &[(String, bool)]) -> BTreeMap<&str, usize> {
    eprintln!("entries=<redacted>");
    let mut result: BTreeMap<&str, usize> = BTreeMap::new();
    for (index, (key, discovered)) in entries.iter().enumerate() {
        let key = key.trim();
        if !key.is_empty()
            && result
                .get(key)
                .is_none_or(|&old| entries[old].1 && !discovered)
        {
            result.insert(key, index);
        }
    }
    eprintln!("owners={}", result.len());
    result
}

/// Match only completed interruptions of the launcher's current turn.
/// Parameters: contexts - projected outcome, token, active and completed turn ids, and UTC instant.
/// Returns: the most recent matched abort per launcher.
fn ends(contexts: Vec<(String, String, String, String, Option<i64>)>) -> BTreeMap<String, i64> {
    eprintln!("contexts=<redacted>");
    let mut result: BTreeMap<String, i64> = BTreeMap::new();
    for (outcome, token, turn, completed, instant) in contexts {
        if outcome == "Interrupted" && !token.is_empty() && !turn.is_empty() && completed == turn {
            if let Some(at) = instant {
                result
                    .entry(token)
                    .and_modify(|previous| *previous = (*previous).max(at))
                    .or_insert(at);
            }
        }
    }
    eprintln!("ends={}", result.len());
    result
}

/// Compose a spoken block notice without reading the full session record.
/// Parameters: model - optional model name; project - project or fallback label; reason - pane banner; phase - blocker kind.
/// Returns: spoken announcement.
fn speech(model: &str, project: &str, reason: &str, phase: &str) -> String {
    eprintln!("model=<redacted> project=<redacted> reason=<redacted> phase={phase}");
    let mut result = String::new();
    if !model.trim().is_empty() {
        result.push_str(&format!("{}. ", model.trim()));
    }
    result.push_str(&format!("Project {} ", project.trim()));
    if phase == INTERRUPTED {
        result.push_str("was interrupted. Work has stopped.");
    } else {
        result.push_str("stopped.");
        for word in reason.split_whitespace() {
            result.push(' ');
            result.push_str(word);
        }
    }
    eprintln!("result=<redacted speech>");
    result
}

/// Compare accepted native starts against the previous interruption.
/// Parameters: start - start instant; end - interruption instant, both UTC microseconds.
/// Returns: whether a later turn has begun.
fn resumed(start: Option<i64>, end: Option<i64>) -> bool {
    eprintln!("start={start:?} end={end:?}");
    let result = start.zip(end).is_some_and(|(s, e)| s > e);
    eprintln!("{result}");
    result
}

#[derive(Deserialize)]
pub struct Observation {
    start: Option<i64>,
    native: Option<i64>,
    anchor: Option<i64>,
    captured: bool,
    banner: Option<(String, String)>,
    previous_phase: String,
    previous_reason: String,
}

impl Observation {
    /// Combine native and captured evidence without rearming on capture failures or stale frames.
    /// Parameters: self - projected lifecycle and pane state for one live session.
    /// Returns: phase, recovery protection and changes to interruption and speech bookkeeping.
    fn resolve(self) -> Value {
        eprintln!("self=<redacted>");
        let native = self.native.is_some() && !resumed(self.start, self.native);
        let unknown = !native && !self.captured;
        let mut active = if native {
            Some((
                INTERRUPTED.to_owned(),
                "Conversation interrupted".to_owned(),
            ))
        } else {
            self.banner
        };
        let interrupted = active
            .as_ref()
            .is_some_and(|(phase, _)| phase == INTERRUPTED);
        if interrupted && !native && resumed(self.start, self.anchor) {
            active = None;
        }
        let previous = self.previous_phase.trim().to_uppercase();
        let rearm = !native
            && previous == STOPPED
            && active.as_ref().is_some_and(|(phase, reason)| {
                phase != STOPPED || self.previous_reason.trim() != reason
            });
        let changed = active.as_ref().is_some_and(|(phase, reason)| {
            self.previous_phase != *phase || self.previous_reason != *reason
        });
        let result = json!({
            "native": native, "protected": unknown || active.is_some(),
            "clear_anchor": !unknown && !interrupted, "active":active,
            "changed":changed, "rearm":rearm,
            "log_phase":!native && active.as_ref().is_some_and(|(phase,_)| *phase != previous)
        });
        eprintln!("result=<redacted observation>");
        result
    }
}

/// Dispatch projected session and announcement requests.
/// Parameters: query - typed inputs for a single monitor decision.
/// Returns: requested value without accessing tmux, tracker storage or the speech engine.
pub fn answer(query: Query) -> Value {
    eprintln!("query=<redacted>");
    let result = match query {
        Query::Starts { output } => json!(starts(&output)),
        Query::Names { names, live } => json!(names
            .iter()
            .map(|s| s.trim())
            .filter(|s| s.starts_with("acc-") && live.as_ref().is_none_or(|set| set.contains(*s)))
            .collect::<BTreeSet<_>>()),
        Query::Owners { entries } => json!(owners(&entries)),
        Query::Ends { contexts } => json!(ends(contexts)),
        Query::Speech {
            model,
            project,
            reason,
            phase,
        } => json!(speech(&model, &project, &reason, &phase)),
        Query::Reason {
            phase,
            reason,
            times,
        } => json!(transition::reason(&phase, &reason, &times)),
        Query::Key { token, reason } => json!(transition::key(&token, &reason)),
        Query::Resumed { start, end } => json!(resumed(start, end)),
        Query::Observe(observation) => observation.resolve(),
        Query::Recover { phase, protected } => json!(transition::expired(&phase, protected)),
        Query::Targets {
            live,
            registry,
            tokens,
        } => transition::targets(live, registry, tokens),
        Query::Tick(tick) => transition::observe(tick),
        Query::Recovery { records, protected } => transition::recover(records, protected),
    };
    eprintln!("result=<redacted>");
    result
}
