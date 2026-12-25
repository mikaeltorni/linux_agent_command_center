//! Decides which phase an agent terminal is in, and why.
//!
//! The screen, the recorded turn and the finish hooks can disagree. The order
//! of the rules below settles which one wins.

use crate::clock::{iso_micros, parse_iso};
use serde::{Deserialize, Serialize};

/// Microseconds in one second.
const SECOND: f64 = 1_000_000.0;
/// A visible prompt must stay quiet this long before a run counts as finished.
///
/// Ticks land about six seconds apart under load, so one quiet sample between
/// two tool calls must not end a run.
const PROMPT_GRACE: f64 = 10.0;
/// A finish hook this recent still outranks activity seen on the screen.
const HOOK_GRACE: f64 = 10.0;
/// A new terminal paints its first screen within this time.
const STARTUP_SETTLE: f64 = 90.0;

/// Phase of an agent.
#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "UPPERCASE")]
pub enum Phase {
    /// The agent works.
    Running,
    /// The agent waits for an answer.
    Attn,
    /// The agent finished.
    Done,
    /// The text box holds unsent text.
    Draft,
    /// A provider limit or error ended the run.
    Stopped,
    /// The user ended the run.
    Interrupted,
}

/// Phase with the rule that chose it.
#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
pub struct Decision {
    /// Chosen phase.
    phase: Phase,
    /// Name of the rule. Snapshots and logs show it.
    reason: &'static str,
}

/// What the terminal shows. Absent for an empty capture.
#[derive(Debug, Default, Deserialize)]
pub struct Screen {
    /// A turn is running.
    in_progress: bool,
    /// Finish marker, or empty text.
    completed: String,
    /// Claude waits for agents it started.
    background: bool,
    /// Typed text, or empty text.
    draft: String,
    /// The text box is visible.
    composer: bool,
    /// Codex shows older output.
    history: bool,
    /// Banner of an interrupted run.
    interrupted: Option<String>,
    /// Banner that stops a run.
    stopped: Option<String>,
}

/// Recorded turn of the agent. Times are ISO text, or empty.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Turn {
    /// The turn is open.
    active: bool,
    /// Codex named the open turn.
    named: bool,
    /// OpenCode's own database supplied the turn.
    opencode: bool,
    /// State that Antigravity reports, or empty text.
    native_state: String,
    /// Phase the tracker saved.
    run_phase: String,
    /// Start of the turn.
    started: String,
    /// End of the turn.
    completed: String,
    /// Interruption that the agent itself reported.
    native_interrupted: String,
    /// Interruption or stop that ACC saw.
    interrupted: String,
}

/// Completion that earlier samples established.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Earlier {
    /// Time of the confirmed completion, or empty text.
    completed: String,
    /// A run was seen since the last completion.
    run_seen: bool,
    /// Finish marker of the last completion.
    footer: Option<String>,
}

/// One terminal at one moment.
#[derive(Debug, Deserialize)]
pub struct Query {
    /// The terminal still exists.
    alive: bool,
    /// Agent program, such as `codex`.
    kind: String,
    /// Time of the sample.
    now: String,
    /// What the terminal shows.
    screen: Option<Screen>,
    /// Recorded turn.
    #[serde(default)]
    turn: Turn,
    /// Earlier completion.
    #[serde(default)]
    earlier: Earlier,
    /// Last activity of any kind.
    activity: Option<String>,
    /// Last change of the terminal.
    written: Option<String>,
    /// Question reported for this agent's project.
    attention: Option<String>,
    /// Creation of the terminal.
    opened: Option<String>,
    /// The account waits for a quota reset.
    #[serde(default)]
    waits_for_reset: bool,
    /// Seconds after which a changed screen counts as idle.
    idle_seconds: f64,
    /// Seconds after which a terminal without a text box counts as finished.
    inactive_seconds: Option<f64>,
}

/// Decision with the completion evidence that later stages need.
#[derive(Debug, PartialEq, Serialize)]
pub struct Evidence {
    /// Phase and rule.
    #[serde(flatten)]
    decision: Decision,
    /// Finish marker on the screen, or empty text.
    completed_footer: String,
    /// The marker was not there at the last completion.
    new_footer: bool,
    /// The recorded turn began before the confirmed completion.
    completed_stale_hook: bool,
    /// Time of the confirmed completion.
    confirmed_completion: Option<String>,
    /// Start of the recorded turn.
    hook_start: Option<String>,
    /// End of the recorded turn.
    hook_end: Option<String>,
    /// That end closed the recorded turn.
    hook_ended: bool,
}

/// Pair a phase with its rule.
///
/// Parameters: phase - chosen phase; reason - rule name.
/// Returns: the decision.
fn decide(phase: Phase, reason: &'static str) -> Decision {
    Decision { phase, reason }
}

/// Read an optional time.
///
/// Parameters: text - ISO text or None.
/// Returns: microseconds since the epoch, or None.
fn instant(text: &Option<String>) -> Option<i64> {
    text.as_deref().and_then(parse_iso)
}

/// Measure the time between two instants.
///
/// Parameters: later, earlier - microseconds since the epoch.
/// Returns: seconds, negative when the order is reversed.
fn seconds(later: i64, earlier: i64) -> f64 {
    (later - earlier) as f64 / SECOND
}

/// Find an interruption or stop that still holds.
///
/// Parameters: turn - recorded turn; screen - terminal content, or None when empty.
/// Returns: the blocked phase, or None.
fn blocked(turn: &Turn, screen: Option<&Screen>) -> Option<Phase> {
    let shown = screen.and_then(|screen| match (&screen.interrupted, &screen.stopped) {
        (Some(text), _) if !text.is_empty() => Some(Phase::Interrupted),
        (_, Some(text)) if !text.is_empty() => Some(Phase::Stopped),
        _ => None,
    });
    let resumed = parse_iso(&turn.interrupted)
        .zip(parse_iso(&turn.started))
        .is_some_and(|(interrupted, started)| started > interrupted);
    // The agent's own report owns the turn even when scrolled output hides it.
    if parse_iso(&turn.native_interrupted).is_some() && !resumed {
        return Some(Phase::Interrupted);
    }
    let saved = turn.run_phase.trim().to_uppercase();
    // Without a capture, or while the banner stays, the saved phase holds.
    if saved == "INTERRUPTED" && !resumed && screen.is_none() {
        return Some(Phase::Interrupted);
    }
    let shown = shown.filter(|phase| !(resumed && *phase == Phase::Interrupted));
    if saved == "STOPPED" && shown != Some(Phase::Interrupted) {
        return Some(Phase::Stopped);
    }
    shown
}

/// Decide the phase from the screen and the recorded turn.
///
/// Parameters: query - one terminal; now - sample time.
/// Returns: the first rule that applies.
fn tracked(query: &Query, now: i64) -> Decision {
    if !query.alive {
        return decide(Phase::Done, "session-dead");
    }
    let turn = &query.turn;
    if let Some(phase) = blocked(turn, query.screen.as_ref()) {
        return decide(phase, "blocked-state");
    }
    let empty = Screen::default();
    let screen = query.screen.as_ref().unwrap_or(&empty);
    let typed = !screen.draft.is_empty();
    let written = instant(&query.written);
    if !turn.active && screen.history && !typed {
        return decide(Phase::Done, "history-viewport");
    }
    if screen.in_progress {
        return decide(Phase::Running, "in-flight-footer");
    }
    if turn.active && typed {
        return decide(Phase::Running, "active-turn-with-draft");
    }
    // A question belongs to a project, not to one terminal. Later output, a
    // later finish or typed text shows that this terminal did not ask it.
    let asked = instant(&query.attention).is_some_and(|asked| {
        !written.is_some_and(|at| at > asked)
            && !parse_iso(&turn.completed).is_some_and(|at| at >= asked)
    });
    if asked && !typed {
        return decide(Phase::Attn, "attention-pulse");
    }
    let fresh = parse_iso(&turn.started).is_some_and(|at| seconds(now, at) <= PROMPT_GRACE);
    if turn.active && !fresh && !screen.completed.is_empty() {
        return decide(Phase::Done, "completed-footer");
    }
    if typed {
        return decide(Phase::Draft, "typed-draft");
    }
    // A terminal without any known activity is idle, not busy.
    let idle = instant(&query.activity).map_or(f64::INFINITY, |at| seconds(now, at).max(0.0));
    if idle <= query.idle_seconds.max(0.0) {
        return decide(Phase::Running, "recent-pane-activity");
    }
    if screen.composer {
        return if idle <= PROMPT_GRACE {
            decide(Phase::Running, "empty-prompt-grace")
        } else {
            decide(Phase::Done, "settled-empty-prompt")
        };
    }
    if !turn.active {
        return if query.inactive_seconds.is_some_and(|limit| limit.max(0.0) <= idle) {
            decide(Phase::Done, "inactive-shell-timeout")
        } else {
            decide(Phase::Running, "inactive-shell-grace")
        };
    }
    if written.is_none() {
        return decide(Phase::Done, "active-turn-without-pane-write");
    }
    decide(Phase::Running, "active-turn-pane-write")
}

/// Keep a named Codex turn running, and ignore a new terminal's first paint.
///
/// Parameters: decision - phase so far; query - one terminal; now - sample time.
/// Returns: the corrected decision.
fn settle(decision: Decision, query: &Query, now: i64) -> Decision {
    let turn = &query.turn;
    let kept = matches!(decision.phase, Phase::Running | Phase::Stopped | Phase::Interrupted);
    // Codex records the end of its turn, so old finish markers cannot end it.
    // Without a turn name the marker stands in for a missed finish hook.
    if query.kind == "codex"
        && turn.active
        && !kept
        && (decision.reason != "completed-footer" || turn.named)
    {
        return decide(Phase::Running, "active-turn-hook");
    }
    let proven = matches!(decision.reason, "in-flight-footer" | "active-turn-pane-write");
    // The age counts at the last change. A setup screen that stays still must
    // not become a run later.
    let changed = instant(&query.activity).unwrap_or(now);
    let young = instant(&query.opened).is_some_and(|at| seconds(changed, at) < STARTUP_SETTLE);
    if decision.phase == Phase::Running && !turn.active && !proven && young {
        return decide(Phase::Done, "startup-paint");
    }
    decision
}

/// Let a finish hook outrank activity that was only inferred.
///
/// Parameters: decision - phase so far; query - one terminal; since_end - seconds since the hook, or None without one.
/// Returns: the corrected decision.
fn finish(decision: Decision, query: &Query, since_end: Option<f64>) -> Decision {
    let Some(since_end) = since_end else { return decision };
    let recent = (0.0..=HOOK_GRACE).contains(&since_end);
    if recent
        && matches!(
            decision.reason,
            "recent-pane-activity" | "empty-prompt-grace" | "inactive-shell-grace"
        )
    {
        return decide(Phase::Done, "completed-hook");
    }
    let background = query.screen.as_ref().is_some_and(|screen| screen.background);
    // A finished turn can leave its last spinner. Claude also sends the hook
    // while agents it started still run.
    if decision.reason == "in-flight-footer" && !(query.kind == "claude" && background) {
        if query.screen.as_ref().is_some_and(|screen| !screen.draft.is_empty()) {
            return decide(Phase::Draft, "completed-hook-with-draft");
        }
        if query.kind == "vibe" && recent {
            return decide(Phase::Done, "completed-hook");
        }
    }
    decision
}

/// Let the state that OpenCode or Antigravity reports outrank the screen.
///
/// Parameters: decision - phase so far; turn - recorded turn.
/// Returns: the corrected decision.
fn native(mut decision: Decision, turn: &Turn) -> Decision {
    if matches!(decision.phase, Phase::Interrupted | Phase::Stopped) {
        return decision;
    }
    if turn.opencode && decision.phase != Phase::Attn {
        if turn.active {
            decision = decide(Phase::Running, "opencode-native-turn");
        } else if decision.phase == Phase::Running {
            decision = decide(Phase::Done, "opencode-native-end");
        }
    }
    match turn.native_state.as_str() {
        "working" | "tool_use" => decide(Phase::Running, "antigravity-native-turn"),
        "idle" | "error" if decision.phase == Phase::Running => {
            decide(Phase::Done, "antigravity-native-end")
        }
        _ => decision,
    }
}

/// Decode a terminal and decide its phase.
///
/// Parameters: terminal - JSON form of a query.
/// Returns: the phase with its completion evidence, or an error for an unusable query.
pub fn read(terminal: serde_json::Value) -> Result<Evidence, String> {
    resolve(&serde_json::from_value(terminal).map_err(|error| error.to_string())?)
}

/// Decide the phase of one terminal.
///
/// Parameters: query - one terminal at one moment.
/// Returns: the phase with its completion evidence, or an error for a bad sample time.
fn resolve(query: &Query) -> Result<Evidence, String> {
    let now = parse_iso(&query.now).ok_or("the sample time is not ISO text")?;
    let (turn, earlier) = (&query.turn, &query.earlier);
    let footer = query.screen.as_ref().map_or("", |screen| screen.completed.as_str());
    let confirmed = parse_iso(&earlier.completed);
    let started = parse_iso(&turn.started);
    let ended = parse_iso(&turn.completed);
    let stale = confirmed.zip(started).is_some_and(|(done, start)| start <= done);
    let new_footer = !footer.is_empty() && earlier.footer.as_deref() != Some(footer);
    let mut decision = settle(tracked(query, now), query, now);
    let proven = (earlier.run_seen && new_footer) || !earlier.completed.is_empty();
    let shown = !footer.is_empty() || (confirmed.is_some() && !query.waits_for_reset);
    // A proven finish survives scrolling and idle redraws. A new countdown,
    // spinner, turn, draft or question outranks it.
    if (!turn.active || stale)
        && proven
        && shown
        && matches!(decision.phase, Phase::Running | Phase::Done)
        && decision.reason != "in-flight-footer"
    {
        decision = decide(Phase::Done, "completed-footer");
    }
    let closed = ended.filter(|end| !turn.active && started.is_none_or(|start| *end >= start));
    decision = finish(decision, query, closed.map(|end| seconds(now, end)));
    Ok(Evidence {
        decision: native(decision, turn),
        completed_footer: footer.to_owned(),
        new_footer,
        completed_stale_hook: stale,
        confirmed_completion: confirmed.map(iso_micros),
        hook_start: started.map(iso_micros),
        hook_end: ended.map(iso_micros),
        hook_ended: closed.is_some(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A named Codex turn outlives an old finish marker; an unnamed one does not.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn a_named_codex_turn_outlives_a_finish_marker() {
        for (named, phase) in [(true, Phase::Running), (false, Phase::Done)] {
            let query: Query = serde_json::from_value(serde_json::json!({
                "alive": true, "kind": "codex", "now": "2026-01-01T00:10:00Z",
                "screen": {"in_progress": false, "completed": "Worked for 5s", "background": false,
                           "draft": "", "composer": true, "history": false},
                "turn": {"active": true, "named": named, "started": "2026-01-01T00:00:00Z"},
                "idle_seconds": 0.75, "inactive_seconds": 120.0,
            }))
            .unwrap();
            assert_eq!(resolve(&query).unwrap().decision.phase, phase);
        }
    }
}
