//! Works out when each agent's run started and ended, once per status pass.
//!
//! One request covers every terminal, so the history stays in this library between passes.

pub mod history;

use crate::clock::{iso_micros, parse_iso};
use crate::goal_clock;
use history::{History, Record, Sample};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex, PoisonError};

/// Microseconds in one second.
const SECOND: i64 = 1_000_000;
/// The monitor can sample before the footer's next redraw. A proven run survives that gap.
const FOOTER_HOLD: i64 = 15 * SECOND;
/// Clock offsets beyond this many seconds come from a damaged file.
const OFFSET_LIMIT: f64 = 32_503_680_000.0;

/// Histories by file, kept between passes.
static HISTORIES: LazyLock<Mutex<HashMap<PathBuf, History>>> = LazyLock::new(Mutex::default);

/// All terminals of one status pass.
#[derive(Debug, Deserialize)]
pub struct Query {
    /// History file. Without one, no work times are kept.
    history: Option<PathBuf>,
    /// Time of the pass.
    now: String,
    /// The terminals.
    terminals: Vec<Terminal>,
}

/// Session whose goal is read.
#[derive(Debug, Deserialize)]
struct Goal {
    /// The session runs Grok, not Codex.
    grok: bool,
    /// Data folder of the CLI's account.
    home: String,
    /// Session ID of the CLI.
    thread: String,
}

/// One terminal after its phase is settled. Times are ISO text.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
struct Terminal {
    /// Terminal name.
    name: String,
    /// Agent program, such as `codex`.
    kind: String,
    /// Agent program in the tracker's record. Empty without a record.
    agent_kind: String,
    /// Published phase.
    phase: String,
    /// Rule that chose the phase.
    reason: String,
    /// A quota wait holds the agent.
    limited: bool,
    /// A turn is open.
    active: bool,
    /// Recorded start of the turn.
    started: String,
    /// Recorded end of the turn.
    ended: String,
    /// Creation of the terminal.
    session_started: Option<String>,
    /// Seconds shown by the footer now and in the last pass.
    footer_elapsed: Option<i64>,
    previous_footer_elapsed: Option<i64>,
    /// The footer's counter moved since the last pass.
    footer_advancing: bool,
    /// Last time the counter moved.
    footer_progress: String,
    /// Finish marker on the screen, and whether it is new.
    completed_footer: String,
    new_footer: bool,
    /// The end hook ran for this turn.
    hook_ended: bool,
    /// Session whose goal applies.
    goal: Option<Goal>,
    /// The screen reports a busy model. None for an empty capture.
    capacity: Option<bool>,
    /// Facts kept from the last pass.
    memo: Memo,
}

/// Facts about a terminal that the next pass needs.
#[derive(Clone, Debug, Default, Deserialize, Serialize)]
#[serde(default)]
struct Memo {
    /// A run was proven and has not finished yet.
    ready_run_seen: bool,
    /// Time of the last finish, or empty text.
    ready_completed_at: String,
    /// Finish marker already handled.
    ready_footer_last: String,
    /// First time the current task was shown as active, or None when idle.
    display_run_started_at: Option<String>,
    /// State of the pausable clock. A damaged state starts a new clock.
    #[serde(deserialize_with = "clock_or_new")]
    run_clock: Clock,
    /// The model was busy.
    model_at_capacity: bool,
}

/// State of a clock that stops while the agent waits.
#[derive(Clone, Debug, Default, Serialize)]
struct Clock {
    #[serde(skip_serializing_if = "String::is_empty")]
    display_start: String,
    #[serde(skip_serializing_if = "String::is_empty")]
    wait_start: String,
    #[serde(skip_serializing_if = "String::is_empty")]
    native_started_at: String,
    /// Seconds the agent waited so far.
    #[serde(skip_serializing_if = "Option::is_none")]
    offset: Option<f64>,
}

/// Read a clock state, which an older version or a damaged file may have shaped differently.
///
/// Parameters: source - serialized state.
/// Returns: the state, or a new clock when it is unusable.
fn clock_or_new<'de, D: serde::Deserializer<'de>>(source: D) -> Result<Clock, D::Error> {
    eprintln!("source=<redacted clock>");
    let state = serde_json::Value::deserialize(source)?;
    let text = |key: &str| state[key].as_str().unwrap_or_default().to_string();
    let clock = Clock {
        display_start: text("display_start"),
        wait_start: text("wait_start"),
        native_started_at: text("native_started_at"),
        offset: state["offset"].as_f64(),
    };
    eprintln!("clock={clock:?}");
    Ok(clock)
}

/// Run facts of one terminal.
#[derive(Debug, Serialize)]
pub struct Run {
    active_turn: bool,
    last_worked_at: Option<String>,
    ready_completed_at: Option<String>,
    task_started_at: Option<String>,
    run_started_at: Option<String>,
    paused_elapsed: Option<i64>,
    goal_active: bool,
    memo: Memo,
}

/// What the footer of a Codex terminal proves.
#[derive(Debug, Default)]
struct Footer {
    /// The run is in flight.
    working: bool,
    /// The moving counter alone proves it.
    observed: bool,
    /// The counter corrects the start in the history.
    correct_start: bool,
    /// Start of the run.
    started: Option<i64>,
}

/// Work out the run facts of every terminal and save the history.
///
/// Parameters: query - terminals of the pass; events - messages for the caller's log.
/// Returns: the facts in the order of the terminals, or why the time of the pass is unusable.
pub fn read(query: &Query, events: &mut Vec<(String, String)>) -> Result<Vec<Run>, String> {
    let now = parse_iso(&query.now).ok_or_else(|| format!("invalid time {:?}", query.now))?;
    let mut histories = HISTORIES.lock().unwrap_or_else(PoisonError::into_inner);
    let mut history = query.history.as_ref().map(|path| {
        let kept = histories.remove(path).filter(History::is_current);
        kept.unwrap_or_else(|| History::load(path, events))
    });
    let runs = query.terminals.iter().map(|terminal| run(terminal, history.as_mut(), now, events)).collect();
    if let (Some(path), Some(mut history)) = (&query.history, history) {
        history.flush(now, events);
        histories.insert(path.clone(), history);
    }
    Ok(runs)
}

/// Work out the run facts of one terminal.
///
/// Parameters: terminal - settled terminal; history - work times, when kept; now - time of the pass;
///     events - messages for the caller's log.
/// Returns: the facts.
fn run(terminal: &Terminal, history: Option<&mut History>, now: i64, events: &mut Vec<(String, String)>) -> Run {
    let recorded = parse_iso(&terminal.started);
    let ended = parse_iso(&terminal.ended);
    let mut footer = Footer { started: recorded, ..Footer::default() };
    let mut record = Record::default();
    let mut last_worked = None;
    if let Some(history) = history {
        if terminal.kind == "codex" {
            footer = codex_footer(terminal, history.get(&terminal.name).working_since, now);
            if footer.correct_start {
                events.push(("info".into(), format!("Codex run start inferred from advancing footer session={}", terminal.name)));
            }
        } else {
            footer.working = terminal.phase == "RUNNING";
        }
        // Without its end hook, a finished run must not keep moving the finish time on each pass.
        let working = footer.working && !terminal.limited && terminal.reason != "completed-footer";
        let sample = Sample { working, started: footer.started, ended, correct_start: footer.correct_start };
        record = history.observe(&terminal.name, sample, now);
        let turn = footer.started.filter(|_| terminal.active);
        last_worked = record.last_worked_at.max(record.working_since).max(turn).max(ended);
    }
    let mut memo = terminal.memo.clone();
    let ready = ready_cue(terminal, &footer, ended, now, &mut memo, events);
    let task = task_start(terminal, &footer, record.working_since, now, &mut memo);
    let (goal_active, goal_started) = terminal.goal.as_ref().map_or((false, None), |goal| {
        goal_clock::read(&goal_clock::Query {
            grok: goal.grok,
            home: goal.home.clone(),
            thread: goal.thread.clone(),
            now: Some(iso_micros(now)),
            task_started: task.map(iso_micros),
            session_started: terminal.session_started.clone(),
        })
    });
    let goal_started = goal_started.as_deref().and_then(parse_iso).filter(|_| goal_active);
    let shown = task.map(|start| goal_started.unwrap_or(start));
    let old_turn = parse_iso(&memo.run_clock.native_started_at);
    let same_turn = old_turn.is_none() || recorded.is_none() || old_turn == recorded;
    memo.model_at_capacity = matches!(terminal.phase.as_str(), "RATE" | "STOPPED")
        && terminal.capacity.unwrap_or(memo.model_at_capacity && same_turn && !terminal.hook_ended);
    let waiting = matches!(terminal.phase.as_str(), "ATTN" | "RATE") || memo.model_at_capacity;
    let (start, paused_elapsed) = paused_clock(shown, now, terminal.phase == "RUNNING", waiting, recorded, &mut memo.run_clock);
    Run {
        active_turn: terminal.active,
        last_worked_at: last_worked.map(iso_micros),
        ready_completed_at: ready.map(iso_micros),
        task_started_at: task.map(iso_micros),
        run_started_at: start.map(iso_micros),
        paused_elapsed,
        goal_active,
        memo,
    }
}

/// Read a Codex run from its footer counter when the start hook is missing.
///
/// Parameters: terminal - settled terminal; prior - start in the history; now - time of the pass.
/// Returns: whether the run is proven, and its start.
fn codex_footer(terminal: &Terminal, prior: Option<i64>, now: i64) -> Footer {
    let in_flight = terminal.reason == "in-flight-footer";
    let recorded = parse_iso(&terminal.started);
    let open = recorded.filter(|_| terminal.active);
    let ended = parse_iso(&terminal.ended);
    let progress = parse_iso(&terminal.footer_progress);
    let inferred = terminal.footer_elapsed.filter(|_| in_flight && terminal.footer_advancing).map(|s| now - s * SECOND);
    // Without a start hook, the history starts at the first pass. The counter gives the real start.
    let corrects = inferred.is_some_and(|at| prior.is_none_or(|prior| (prior - at).abs() > 2 * SECOND));
    let candidate = if corrects { inferred } else { prior.or(inferred) };
    let observed = in_flight
        && matches!((terminal.footer_elapsed, terminal.previous_footer_elapsed), (Some(new), Some(old)) if new >= old)
        && progress.is_some_and(|at| now - at <= FOOTER_HOLD)
        && candidate.is_some()
        && (ended.is_none() || candidate > ended || progress > ended);
    let replaces = observed && open.is_none();
    Footer {
        working: open.is_some() || observed,
        observed,
        correct_start: corrects && replaces,
        started: if replaces { candidate } else { recorded },
    }
}

/// Track whether a proven run finished.
///
/// A quiet prompt can look finished during a launch or a redraw. Only an end hook, or a finish
/// marker after a proven run, counts.
///
/// Parameters: terminal - settled terminal; footer - proof of the run; ended - recorded end;
///     now - time of the pass; memo - facts to update; events - messages for the caller's log.
/// Returns: when the finished run became ready.
fn ready_cue(
    terminal: &Terminal, footer: &Footer, ended: Option<i64>, now: i64, memo: &mut Memo, events: &mut Vec<(String, String)>,
) -> Option<i64> {
    let in_flight = terminal.reason == "in-flight-footer";
    let mut stamp = parse_iso(&memo.ready_completed_at).filter(|_| !in_flight);
    // Claude records no turn start, so its live spinner proves the run.
    if footer.observed
        || terminal.kind == "claude" && in_flight
        || terminal.active && terminal.phase == "RUNNING" && footer.started.is_some()
    {
        memo.ready_run_seen = true;
        stamp = None;
    }
    let done = terminal.phase == "DONE";
    if done {
        if !terminal.completed_footer.is_empty() && memo.ready_run_seen && terminal.new_footer {
            stamp = Some(now);
            memo.ready_run_seen = false;
            events.push(("info".into(), format!("ready completion confirmed by footer session={}", terminal.name)));
        }
        let newer = stamp.is_none() || footer.started > stamp;
        if !terminal.active && ended.is_some() && ended >= footer.started && newer {
            stamp = ended;
            memo.ready_run_seen = false;
        }
    }
    memo.ready_completed_at = stamp.map(iso_micros).unwrap_or_default();
    if !terminal.completed_footer.is_empty() {
        memo.ready_footer_last.clone_from(&terminal.completed_footer);
    }
    stamp.filter(|_| done)
}

/// Find when the shown task started.
///
/// An active task without a known start is timed from the first pass that showed it.
///
/// Parameters: terminal - settled terminal; footer - proof of the run; since - start in the history;
///     now - time of the pass; memo - facts to update.
/// Returns: the start, or None when nothing runs.
fn task_start(terminal: &Terminal, footer: &Footer, since: Option<i64>, now: i64, memo: &mut Memo) -> Option<i64> {
    eprintln!("terminal=<redacted> footer=<redacted> since={since:?} now={now} memo=<redacted>");
    let recorded = parse_iso(&terminal.started).filter(|_| terminal.active);
    let watched = since.filter(|_| terminal.agent_kind != "codex" || footer.observed);
    let known = recorded.or(watched).filter(|_| !terminal.limited);
    if terminal.phase != "RUNNING" {
        memo.display_run_started_at = None;
        eprintln!("result={known:?}");
        return known;
    }
    let start = known.or_else(|| memo.display_run_started_at.as_deref().and_then(parse_iso)).unwrap_or(now);
    memo.display_run_started_at = Some(iso_micros(start));
    eprintln!("result=Some({start})");
    Some(start)
}

/// Stop a run's clock while the agent waits, and continue it afterwards.
///
/// Parameters: started - start of the shown run; now - time of the pass; running - the agent works;
///     waiting - the agent is blocked; turn - recorded start of the turn; clock - state to update.
/// Returns: the adjusted start, and the fixed elapsed seconds during a wait.
fn paused_clock(
    started: Option<i64>, now: i64, running: bool, waiting: bool, turn: Option<i64>, clock: &mut Clock,
) -> (Option<i64>, Option<i64>) {
    eprintln!("started={started:?} now={now} running={running} waiting={waiting} turn={turn:?} clock={clock:?}");
    let old_turn = parse_iso(&clock.native_started_at);
    let old = if old_turn.is_none() || turn.is_none() || old_turn == turn { std::mem::take(clock) } else { Clock::default() };
    let old_start = parse_iso(&old.display_start);
    let wait_start = parse_iso(&old.wait_start);
    let mut offset = old.offset.filter(|seconds| seconds.abs() < OFFSET_LIMIT).unwrap_or_default();
    *clock = Clock::default();
    let native = turn.or(old_turn).map(iso_micros).unwrap_or_default();
    if waiting {
        let wait = wait_start.unwrap_or(now);
        let base = old_start.or(started).or(turn).unwrap_or(wait);
        *clock = Clock { display_start: iso_micros(base), wait_start: iso_micros(wait), native_started_at: native, offset: Some(offset) };
        let elapsed = ((wait - base) / SECOND).max(0);
        eprintln!("result=(None, Some({elapsed}))");
        return (None, Some(elapsed));
    }
    let Some(started) = started.filter(|_| running) else {
        eprintln!("result=({started:?}, None)");
        return (started, None);
    };
    if let (Some(old), Some(wait)) = (old_start, wait_start) {
        offset = (now - (wait - old).max(0) - started) as f64 / SECOND as f64;
    }
    let shown = started + (offset * SECOND as f64).round_ties_even() as i64;
    *clock = Clock { display_start: iso_micros(shown), wait_start: String::new(), native_started_at: native, offset: Some(offset) };
    eprintln!("result=(Some({shown}), None)");
    (Some(shown), None)
}

#[cfg(test)]
mod tests;
