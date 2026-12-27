//! Prepare state patches and speech requests without touching live terminals.
use super::{speech, Observation, INTERRUPTED, STOPPED};
use crate::{clock::iso_micros, pytext::strip};
use serde::Deserialize;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet};

/// Select the first registered feature for each live terminal.
/// Parameters: live - ordered terminal names; registry - terminal and feature pairs; tokens - tracked owner tokens.
/// Returns: ordered terminal, feature and token triples to capture.
pub(super) fn targets(
    live: Vec<String>,
    registry: Vec<(String, String)>,
    tokens: BTreeMap<String, String>,
) -> Value {
    eprintln!("live=<private> registry=<private> tokens=<private>");
    let mut features = BTreeMap::new();
    for (name, feature) in registry {
        features.entry(name).or_insert(feature);
    }
    let mut rows = Vec::new();
    for name in live {
        if let Some(feature) = features.get(&name) {
            if let Some(token) = tokens.get(feature).filter(|token| !token.is_empty()) {
                rows.push(json!([name, feature, token]));
            }
        }
    }
    eprintln!("result=<capture targets>");
    Value::Array(rows)
}

/// Give repeated interruptions of one turn the same identity.
/// Parameters: phase - block category; reason - banner text; times - normalized turn, interruption and stop times.
/// Returns: identity for the speech ledger.
pub(super) fn reason(phase: &str, reason: &str, times: &[Option<String>]) -> String {
    eprintln!("phase={phase} reason=<private> times=<private>");
    let result = if phase == INTERRUPTED {
        let marker = times.iter().flatten().next().map_or(reason, String::as_str);
        format!("INTERRUPTED:{marker}")
    } else {
        reason.to_owned()
    };
    eprintln!("result=<private>");
    result
}

/// Derive the persisted key for one launcher and announcement.
/// Parameters: token - launcher identity; reason - stable speech identity.
/// Returns: existing ledger digest.
pub(super) fn key(token: &str, reason: &str) -> String {
    eprintln!("token=<private> reason=<private>");
    let result = format!("{:x}", Sha256::digest(format!("{token}\0{reason}")));
    eprintln!("result=<private>");
    result
}

#[derive(Deserialize)]
pub struct Tick {
    observation: Observation,
    token: String,
    now: String,
    times: [Option<String>; 3],
    has_anchor: bool,
    stopped: String,
    model: String,
    project: String,
    voice: String,
    home: String,
}

/// Plan the agent changes before any speech callback, including on failed captures.
/// Parameters: tick - one observation, current timestamps and speech labels.
/// Returns: fields to remove and set, announcement key and speech arguments.
pub(super) fn observe(tick: Tick) -> Value {
    eprintln!("tick=<private>");
    let Tick {
        observation,
        token,
        now,
        mut times,
        has_anchor,
        stopped,
        model,
        project,
        voice,
        home,
    } = tick;
    let native = observation.native.map(iso_micros);
    let previous = strip(&observation.previous_reason).to_owned();
    let mut result = observation.resolve();
    let mut set = json!({});
    let mut remove = Vec::new();
    if result["native"] == true {
        times[1] = native.clone();
        set["native_interrupted_at"] = json!(native);
        set["interrupted_at"] = json!(native);
    } else {
        remove.push("native_interrupted_at");
    }
    if result["clear_anchor"] == true {
        remove.push("interrupted_at");
    }
    if let Some(active) = result["active"].as_array().cloned() {
        let phase = active[0].as_str().unwrap();
        let banner = active[1].as_str().unwrap();
        let stamp = if result["native"] == true {
            native.as_ref().unwrap()
        } else {
            &now
        };
        if result["changed"] == true {
            set["stopped_at"] = json!(stamp);
            times[2] = crate::clock::parse_iso(stamp).map(iso_micros);
        }
        if phase == INTERRUPTED && !has_anchor && result["native"] != true {
            let at = if result["changed"] == true || stopped.is_empty() {
                stamp
            } else {
                &stopped
            };
            set["interrupted_at"] = json!(at);
            times[1] = crate::clock::parse_iso(at).map(iso_micros);
        }
        set["run_phase"] = json!(phase);
        set["stopped_reason"] = json!(banner);
        if result["rearm"] == true && !previous.is_empty() {
            result["forget"] = json!(key(&token, &previous));
        }
        result["key"] = json!(key(&token, &reason(phase, banner, &times)));
        let text = speech(&model, &project, banner, phase);
        result["text"] = json!(text);
        let voice = strip(&voice);
        let voice = if voice.is_empty() { "af_aoede" } else { voice };
        let home = strip(&home);
        result["args"] = json!(["voice", "--text", text, "--voice", voice, "--workspace"]);
        result["extra"] = if home.is_empty() {
            json!([])
        } else {
            json!(["--codex-home", home])
        };
    }
    result["set"] = set;
    result["remove"] = json!(remove);
    eprintln!("result=<state patch>");
    result
}

/// Check whether recovery can clear this previously blocked phase.
/// Parameters: phase - saved lifecycle phase; protected - active or unobserved this tick.
/// Returns: whether the previous block expired.
pub(super) fn expired(phase: &str, protected: bool) -> bool {
    eprintln!("phase={phase} protected={protected}");
    let result =
        !protected && matches!(strip(phase).to_uppercase().as_str(), STOPPED | INTERRUPTED);
    eprintln!("{result}");
    result
}

/// Select expired blocks and the exact records to rearm.
/// Parameters: records - launcher, phase, banner and normalized times; protected - active or unobserved launchers.
/// Returns: original row indices, optional ledger keys and fields to clear.
pub(super) fn recover(
    records: Vec<(String, String, String, Vec<Option<String>>)>,
    protected: BTreeSet<String>,
) -> Value {
    eprintln!("records=<private> protected=<private>");
    let mut rows = Vec::new();
    for (index, (token, phase, banner, times)) in records.into_iter().enumerate() {
        let phase = strip(&phase).to_uppercase();
        if expired(&phase, protected.contains(&token)) {
            let identity = reason(&phase, strip(&banner), &times);
            let forget =
                (!token.is_empty() && !identity.is_empty()).then(|| key(&token, &identity));
            rows.push((index, forget));
        }
    }
    let result =
        json!({"rows":rows,"remove":["run_phase","stopped_reason","stopped_at","stopped_tts_at"]});
    eprintln!("result=<recovery>");
    result
}
