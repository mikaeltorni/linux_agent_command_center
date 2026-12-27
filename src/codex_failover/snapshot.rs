//! Failover checks on projected poller and session fields. No environment or transcript is accepted.

use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Deserialize)]
#[serde(tag = "check", rename_all = "snake_case")]
pub enum Check {
    Target {
        tag: Value,
        legacy: Value,
    },
    Identity {
        codex: bool,
        explicit: String,
        home: String,
        registry: Option<Vec<(String, Value)>>,
    },
    Badge {
        codex: bool,
        instance: Value,
        prefix: String,
    },
    Outline {
        note: String,
        pane: String,
    },
    Schedule(Schedule),
    Timer {
        enabled: bool,
        verified: bool,
        stale: bool,
        authenticated: bool,
    },
    Reset {
        credit_blocked: bool,
        readings: Vec<(i64, bool)>,
    },
    Binding {
        expected: Vec<Value>,
        latest: Vec<Value>,
        transferred: bool,
    },
    Pane {
        name: String,
        output: String,
        status: i32,
    },
}

/// Normalize a quota destination while preserving the original badge representation for display.
/// Parameters: target - integer Codex account or a full badge.
/// Returns: normalized tag for enabled destinations.
pub(super) fn target_tag(target: &Value) -> Option<String> {
    eprintln!("target=<redacted>");
    let result = match target {
        Value::String(tag) if !tag.is_empty() => Some(tag.clone()),
        Value::Number(id) if id.as_i64().is_some_and(|n| n != 0) => Some(format!("CX{id}")),
        _ => None,
    };
    eprintln!("enabled={}", result.is_some());
    result
}

/// Choose the last exhausted deadline or first healthy reset when credits permit.
/// Parameters: credit_blocked - credit exhaustion; readings - active reset epochs paired with exhaustion.
/// Returns: reset epoch, or zero when no reset can be established.
fn reset(credit_blocked: bool, readings: &[(i64, bool)]) -> i64 {
    eprintln!("credit_blocked={credit_blocked} readings=<redacted>");
    let result = if credit_blocked {
        0
    } else {
        readings
            .iter()
            .filter(|(_, exhausted)| *exhausted)
            .map(|r| r.0)
            .max()
            .or_else(|| readings.iter().map(|r| r.0).min())
            .unwrap_or_default()
    };
    eprintln!("{result}");
    result
}

/// Verify a live pane and parse its process identifier before Python reads procfs.
/// Parameters: name - expected session; output - tmux pane reply; status - tmux exit code.
/// Returns: the process identifier or zero on a dead, malformed or mismatched pane.
fn pane(name: &str, output: &str, status: i32) -> u32 {
    eprintln!("name=<redacted> output=<redacted> status={status}");
    let fields = output.split_whitespace().collect::<Vec<_>>();
    let result = match fields.as_slice() {
        [actual, "0", pid] if status == 0 && *actual == name => pid.parse().unwrap_or_default(),
        _ => 0,
    };
    eprintln!("{result}");
    result
}

/// Resolve an explicit account before consulting a legacy home binding.
/// Parameters: codex - native launch; explicit - account pin; home - launch directory; registry - projected homes and ids.
/// Returns: account number, zero if unbound or null when the registry must be read.
fn identity(
    codex: bool,
    explicit: &str,
    home: &str,
    registry: Option<&[(String, Value)]>,
) -> Value {
    eprintln!("codex={codex} explicit=<redacted> home=<redacted> registry=<redacted>");
    let result = if !codex {
        json!(0)
    } else if !explicit.is_empty() && explicit.bytes().all(|b| b.is_ascii_digit()) {
        explicit
            .trim_start_matches('0')
            .parse::<serde_json::Number>()
            .map(Value::Number)
            .unwrap_or(json!(0))
    } else if home.is_empty() {
        json!(0)
    } else if let Some(rows) = registry {
        rows.iter()
            .find(|(path, _)| path == home)
            .map(|(_, id)| id.clone())
            .unwrap_or(json!(0))
    } else {
        Value::Null
    };
    eprintln!("result=<redacted identity>");
    result
}

/// Evaluate a snapshot before reading the timer, inspecting a pane or committing a transfer.
/// Parameters: check - projected account or session data.
/// Returns: identity, schedule, eligibility verdict, reset epoch or pane process identifier.
pub(super) fn evaluate(check: Check) -> Value {
    eprintln!("check=<redacted>");
    let result = match check {
        Check::Target { tag, legacy } => match tag.as_str() {
            Some(s) if !s.is_empty() => tag,
            _ if legacy
                .as_number()
                .is_some_and(|id| !id.to_string().starts_with('-')) =>
            {
                legacy
            }
            _ => json!(0),
        },
        Check::Identity {
            codex,
            explicit,
            home,
            registry,
        } => identity(codex, &explicit, &home, registry.as_deref()),
        Check::Badge {
            codex,
            instance,
            prefix,
        } => {
            if codex && instance.as_u64().is_some_and(|id| id > 0) {
                json!(format!("CX{instance}"))
            } else if !codex && !prefix.is_empty() {
                json!(format!("{prefix}1"))
            } else {
                json!("")
            }
        }
        Check::Outline { note, pane } => json!(if note.trim().is_empty() {
            pane.trim()
        } else {
            note.trim()
        }),
        Check::Schedule(schedule) => schedule.resolve(),
        Check::Timer {
            enabled,
            verified,
            stale,
            authenticated,
        } => json!(enabled && verified && !stale && authenticated),
        Check::Reset {
            credit_blocked,
            readings,
        } => json!(reset(credit_blocked, &readings)),
        Check::Binding {
            expected,
            latest,
            transferred,
        } => json!(!transferred && expected == latest),
        Check::Pane {
            name,
            output,
            status,
        } => json!(pane(&name, &output, status)),
    };
    eprintln!("result=<redacted snapshot decision>");
    result
}

#[derive(Deserialize)]
pub struct Schedule {
    current: String,
    enabled: bool,
    verified: bool,
    published: bool,
    peer_schedules: Vec<bool>,
    target: Value,
    early: bool,
    eligible: Vec<String>,
    fallback: Value,
    legacy_early: bool,
}

impl Schedule {
    /// Resolve a source tile, falling back only when the entire poll predates schedules.
    /// Parameters: self - source readings, eligible destinations and saved session defaults.
    /// Returns: destination, early trigger and legacy mode.
    fn resolve(self) -> Value {
        eprintln!("self=<redacted>");
        let Schedule {
            current,
            enabled,
            verified,
            published,
            peer_schedules,
            target,
            early,
            eligible,
            fallback,
            legacy_early,
        } = self;
        let off = json!([0, false, false]);
        let result = if !enabled || !verified || current.is_empty() {
            off
        } else if published {
            let allowed =
                target_tag(&target).is_some_and(|tag| tag != current && eligible.contains(&tag));
            json!([if allowed { target } else { json!(0) }, early, false])
        } else if peer_schedules.contains(&true) {
            off
        } else {
            json!([fallback, legacy_early, true])
        };
        eprintln!("result=<redacted schedule>");
        result
    }
}
