//! Turns the published agent states into outline commands and Kitty border colors.

use super::glow::Rgb;
use super::targets::{Finder, SHARED_ADDRESS, Target, environment};
use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde::Deserialize;
use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::io::Write;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::time::Duration;

const FOCUS_COLOR: Rgb = [0x00, 0xff, 0xe6];
const OPACITY: f64 = 0.78;
const THICKNESS: i32 = 4;
const KITTY_WAIT: Duration = Duration::from_secs(2);
/// Kitty processes asked for the display.
const PROCESSES: usize = 12;

/// Account banner.
#[derive(Clone, Debug, Deserialize)]
pub struct Timer {
    prefix: String,
    deadline: f64,
    rgb: Rgb,
    #[serde(default)]
    preferred: bool,
    #[serde(default)]
    fallback: String,
    /// The agent waits for this limit.
    #[serde(default)]
    limited: bool,
}

/// Work clock.
#[derive(Clone, Debug, Deserialize)]
pub struct Clock {
    rgb: Rgb,
    since: f64,
    /// `run`, `wait`, `pause` or `ago`.
    mode: String,
    #[serde(default)]
    behind: i64,
    #[serde(default)]
    unpushed: i64,
    #[serde(default)]
    estimate: String,
    #[serde(default)]
    launch: String,
    #[serde(default)]
    native_start: i64,
}

/// One agent terminal.
#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct Agent {
    tmux: String,
    phase: String,
    project_color: Option<[i64; 3]>,
    timer: Option<Timer>,
    clock: Option<Clock>,
    tags: Vec<String>,
    /// Plan file or project folder.
    plan: String,
    completion: String,
    draft: bool,
}

/// State wanted by the publisher.
#[derive(Debug, Deserialize)]
pub struct Request {
    /// Agents by terminal.
    agents: BTreeMap<String, Agent>,
    /// Known windows; they are looked up when missing.
    targets: Option<Vec<Target>>,
    /// Outline program.
    program: PathBuf,
}

/// Why a border has its color.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Source {
    Phase,
    Focus,
    Limit,
    Project,
}

/// Outlines that are shown now.
#[derive(Default)]
pub struct Outlines {
    finder: Finder,
    helper: Option<Child>,
    /// Last command by kind and terminal.
    sent: HashMap<(&'static str, String), String>,
    /// Kitty border by terminal: its color, or nothing when it is hidden.
    borders: BTreeMap<String, (Rgb, bool)>,
}

impl Outlines {
    /// Show the wanted state.
    ///
    /// Parameters: self - outlines; request - agents.
    /// Returns: problems for the caller's log.
    pub fn sync(&mut self, request: &Request) -> Vec<String> {
        let mut problems = Vec::new();
        let agents = &request.agents;
        let targets = match &request.targets {
            Some(targets) => targets.clone(),
            None => self.find(&agents.iter().map(|(note, agent)| (note.clone(), agent.tmux.clone())).collect()),
        };
        let focus = if targets.is_empty() { None } else { crate::window_select::active_window() };
        let focused = |note: &str| focus.is_some_and(|focus| targets.iter().any(|t| t.note_id == note && t.platform_window_id == focus));
        let mut lines = Vec::new();
        let mut shown = BTreeSet::new();
        for (note, agent) in agents {
            let window = targets.iter().rev().find(|target| target.note_id == *note && target.platform_window_id != 0);
            let Some(window) = window.filter(|_| !note.is_empty() && !note.contains(char::is_whitespace)) else { continue };
            shown.insert(note.clone());
            lines.extend(commands(note, agent, window.platform_window_id, focused(note)));
        }
        if let Err(error) = self.send(&request.program, lines, &shown) {
            problems.push(format!("outline helper unavailable: {error}"));
        }
        self.kitty_borders(agents, &targets, &shown, focused);
        problems
    }

    /// Find the Kitty windows of terminals.
    ///
    /// Parameters: self - outlines; sessions - tmux session by terminal.
    /// Returns: the windows.
    pub fn find(&mut self, sessions: &BTreeMap<String, String>) -> Vec<Target> {
        self.finder.find(sessions)
    }

    /// Send changed commands to the outline program, starting it when needed.
    ///
    /// Parameters: self - outlines; program - outline program; lines - kind, terminal and command, empty for an
    /// absent part; shown - terminals that have an outline.
    /// Returns: nothing, or why the program cannot be reached; everything is sent again next time.
    fn send(&mut self, program: &PathBuf, lines: Vec<(&'static str, String, String)>, shown: &BTreeSet<String>) -> std::io::Result<()> {
        let alive = self.helper.as_mut().is_some_and(|helper| matches!(helper.try_wait(), Ok(None)));
        if !alive {
            self.sent.clear();
            self.helper = None;
            if shown.is_empty() {
                return Ok(());
            }
            let mut command = Command::new(program);
            command.envs(session_display()).stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null());
            self.helper = Some(command.spawn()?);
        }
        let mut text = String::new();
        let gone: BTreeSet<String> = self.sent.keys().map(|(_, note)| note).filter(|note| !shown.contains(*note)).cloned().collect();
        for note in gone {
            text += &format!("REMOVE {note}\n");
            self.sent.retain(|(_, known), _| *known != note);
        }
        for (kind, note, line) in lines {
            let key = (kind, note);
            if self.sent.get(&key).map_or("", String::as_str) != line {
                text += &if line.is_empty() { format!("{kind} {} -\n", key.1) } else { format!("{kind} {} {line}\n", key.1) };
                self.sent.insert(key, line);
            }
        }
        let input = self.helper.as_mut().and_then(|helper| helper.stdin.as_mut());
        let result = input.map_or(Ok(()), |input| input.write_all(text.as_bytes()));
        if result.is_err() {
            self.close();
        }
        result
    }

    /// Color Kitty's own borders, which show between splits.
    ///
    /// Parameters: self - outlines; agents - agents by terminal; targets - windows; shown - terminals with an outline;
    /// focused - tells whether a terminal has the keyboard.
    /// Returns: None.
    fn kitty_borders(&mut self, agents: &BTreeMap<String, Agent>, targets: &[Target], shown: &BTreeSet<String>, focused: impl Fn(&str) -> bool) {
        let gone: Vec<String> = self.borders.keys().filter(|note| !agents.contains_key(*note)).cloned().collect();
        for note in gone {
            self.borders.remove(&note);
        }
        for (note, agent) in agents {
            let (color, source) = color(agent, focused(note));
            // A finished terminal shows only the glow.
            let hidden = shown.contains(note) && source == Source::Phase && phase(agent) == "DONE";
            let own = targets.iter().filter(|target| target.note_id == *note && ![SHARED_ADDRESS, ""].contains(&target.listen_on.as_str()));
            let own: Vec<&Target> = own.collect();
            if own.is_empty() || self.borders.get(note) == Some(&(color, hidden)) {
                continue;
            }
            // Every window must be tried.
            if own.iter().map(|target| paint_border(target, (!hidden).then_some(color))).filter(|done| *done).count() > 0 {
                self.borders.insert(note.clone(), (color, hidden));
            }
        }
    }

    /// Stop the outline program.
    ///
    /// Parameters: self - outlines.
    /// Returns: None.
    pub fn close(&mut self) {
        if let Some(mut helper) = self.helper.take() {
            // The program ends with its input.
            drop(helper.stdin.take());
            std::thread::spawn(move || helper.wait());
        }
        self.sent.clear();
    }
}

/// Read an agent's phase.
///
/// Parameters: agent - agent.
/// Returns: the phase in capitals.
fn phase(agent: &Agent) -> String {
    agent.phase.trim().to_uppercase()
}

/// Choose the border color.
///
/// Parameters: agent - agent; focused - it has the keyboard.
/// Returns: the color and its reason.
fn color(agent: &Agent, focused: bool) -> (Rgb, Source) {
    let unknown = [0x7f, 0x8e, 0xa3];
    let by_phase = match phase(agent).as_str() {
        "RUNNING" => [0xe6, 0xc2, 0x00],
        "ATTN" | "WAITING" => [0xff, 0xb4, 0x54],
        "DONE" | "DRAFT" => [0x22, 0xc5, 0x5e],
        "STOPPED" => [0xef, 0x44, 0x44],
        "INTERRUPTED" => return ([0xef, 0x44, 0x44], Source::Phase),
        "RATE" => [0xf4, 0x72, 0xb6],
        _ => unknown,
    };
    if focused {
        (FOCUS_COLOR, Source::Focus)
    } else if agent.timer.as_ref().is_some_and(|timer| timer.limited) {
        ([0xf4, 0x72, 0xb6], Source::Limit)
    } else if let (true, Some(project)) = (phase(agent).is_empty(), agent.project_color) {
        (project.map(|part| part.clamp(0, 255) as u8), Source::Project)
    } else {
        (by_phase, Source::Phase)
    }
}

/// Write the outline commands of an agent.
///
/// Parameters: note - terminal; agent - agent; window - X11 window; focused - it has the keyboard.
/// Returns: kind, terminal and values, empty for an absent part.
fn commands(note: &str, agent: &Agent, window: i64, focused: bool) -> [(&'static str, String, String); 7] {
    let encode = |text: &str| STANDARD.encode(text);
    let part = |[r, g, b]: Rgb| format!("{r} {g} {b}");
    let limited = agent.timer.as_ref().is_some_and(|timer| timer.limited);
    let completion = if limited { "" } else { agent.completion.trim() };
    let border = format!("{window} {} {OPACITY:.3} {THICKNESS} {completion}", part(color(agent, focused).0));
    let label = agent.timer.as_ref().map_or_else(String::new, |timer| {
        let next = if timer.fallback.is_empty() { "-" } else { &timer.fallback };
        format!("{} {} {} {} {next}", part(timer.rgb), timer.deadline as i64, encode(&timer.prefix), u8::from(timer.preferred))
    });
    let age = agent.clock.as_ref().map_or_else(String::new, |clock| {
        let Clock { since, mode, behind, unpushed, native_start, .. } = clock;
        let estimate = if clock.estimate.is_empty() { "-".into() } else { encode(&clock.estimate) };
        let launch = if clock.launch.is_empty() { String::new() } else { format!(" {} {native_start}", encode(&clock.launch)) };
        format!("{} {} {mode} {behind} {estimate} {unpushed}{launch}", part(clock.rgb), *since as i64)
    });
    let names: Vec<&str> = agent.tags.iter().map(|name| name.trim()).filter(|name| !name.is_empty()).collect();
    let tags = if names.is_empty() { String::new() } else { format!("232 236 244 {}", encode(&names.join(" · "))) };
    let plan = Some(agent.plan.trim()).filter(|plan| plan.starts_with('/')).map(encode).unwrap_or_default();
    let flag = |on: bool| u8::from(on).to_string();
    let row = |kind, line| (kind, note.to_string(), line);
    [
        // The number file needs to know at once whether the agent works.
        row("PROGRESS", flag(phase(agent) != "DONE")),
        row("UPSERT", border.trim_end().into()),
        row("LABEL", label),
        row("AGE", age),
        row("TAGS", tags),
        row("WORKFLOW", plan),
        row("DRAFT", flag(agent.draft || phase(agent) == "DRAFT")),
    ]
}

/// Color the border of one Kitty window.
///
/// Parameters: target - window; color - color, or nothing to hide the border.
/// Returns: true when Kitty accepted it.
fn paint_border(target: &Target, color: Option<Rgb>) -> bool {
    let place = if target.window_id.trim().is_empty() {
        format!("env:KBW_IN_PROGRESS_NOTE_ID={}", target.note_id)
    } else {
        format!("id:{}", target.window_id.trim())
    };
    let run = |name: &str, words: &[String]| {
        let mut command = Command::new("kitty");
        command.args(["@", "--to", &target.listen_on, name]);
        if name == "set-colors" {
            command.arg("--configured");
        }
        crate::process::output_within(command.args(["--match", &place]).args(words), KITTY_WAIT).is_ok()
    };
    let Some([r, g, b]) = color else { return run("set-colors", &["active_border_color=none".into()]) };
    let colors = ["active", "inactive", "bell"].map(|kind| format!("{kind}_border_color=#{r:02x}{g:02x}{b:02x}"));
    run("set-colors", &colors) && run("set-spacing", &["margin=2".into()])
}

/// Find the display for a caller that was started without one, such as a service.
///
/// Parameters: none; asks running Kitty processes.
/// Returns: the variables that are missing here.
fn session_display() -> HashMap<String, String> {
    let set = |name: &&str| std::env::var(name).is_ok_and(|value| !value.trim().is_empty());
    let missing: Vec<&str> = ["DISPLAY", "XAUTHORITY"].into_iter().filter(|name| !set(name)).collect();
    let mut result = HashMap::new();
    if missing.is_empty() {
        return result;
    }
    // SAFETY: getuid has no preconditions.
    let user = unsafe { libc::getuid() }.to_string();
    let list = crate::process::output_within(Command::new("pgrep").args(["-u", &user, "-x", "kitty"]), KITTY_WAIT).unwrap_or_default();
    for pid in String::from_utf8_lossy(&list).lines().take(PROCESSES).filter_map(|line| line.trim().parse().ok()) {
        let mut env = environment(pid);
        for name in &missing {
            if let Some(value) = env.remove(*name).filter(|value| !value.trim().is_empty() && !result.contains_key(*name)) {
                result.insert((*name).to_string(), value);
            }
        }
        if result.len() == missing.len() {
            break;
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::super::commands::{Change, Command as Read, parse};
    use super::*;
    use serde_json::json;

    /// Build an agent.
    ///
    /// Parameters: value - its fields.
    /// Returns: the agent.
    fn agent(value: serde_json::Value) -> Agent {
        serde_json::from_value(value).expect("agent")
    }

    /// Interruptions win over the focus, which wins over limits and phases.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn chooses_colors() {
        let timer = json!({ "prefix": "CX1", "deadline": 5, "rgb": [1, 2, 3], "limited": true });
        let limited = agent(json!({ "phase": "running", "timer": timer }));
        let project = json!([300, -1, 9]);
        for (agent, focused, expected, source) in [
            (agent(json!({ "phase": "INTERRUPTED" })), true, [0xef, 0x44, 0x44], Source::Phase),
            (limited.clone(), true, FOCUS_COLOR, Source::Focus),
            (limited, false, [0xf4, 0x72, 0xb6], Source::Limit),
            (agent(json!({ "phase": "Running", "project_color": project })), false, [0xe6, 0xc2, 0x00], Source::Phase),
            (agent(json!({ "project_color": project })), false, [255, 0, 9], Source::Project),
            (agent(json!({ "phase": "odd" })), false, [0x7f, 0x8e, 0xa3], Source::Phase),
        ] {
            assert_eq!(color(&agent, focused), (expected, source));
        }
    }

    /// The outline program understands every command.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn writes_readable_commands() {
        let full = agent(json!({
            "phase": "DONE", "completion": "2026-01-02T03:04:05+00:00", "tags": ["docs", " ", "ü"], "plan": "/p/tmp/workflow.md", "draft": true,
            "timer": { "prefix": "CX1 · 5%", "deadline": 9.5, "rgb": [1, 2, 3], "preferred": true, "fallback": "CX2" },
            "clock": { "rgb": [4, 5, 6], "since": 40, "mode": "run", "behind": 1, "unpushed": 2, "estimate": "~5m", "launch": "x y", "native_start": 7 },
        }));
        let mut read = Vec::new();
        for agent in [&full, &Agent::default()] {
            for (kind, note, line) in commands("n", agent, 77, false) {
                let line = if line.is_empty() { "-".into() } else { line };
                match parse(&format!("{kind} {note} {line}")) {
                    Some(Read::Change { change, .. }) => read.push(change),
                    other => panic!("{kind}: {other:?}"),
                }
            }
        }
        let Change::Border(border) = &read[1] else { panic!("border") };
        assert_eq!((border.window, border.completion.as_str()), (77, "2026-01-02T03:04:05+00:00"));
        let Change::Age(Some(age)) = &read[3] else { panic!("age") };
        assert_eq!((age.behind, age.unpushed, age.launch.as_str(), age.native_start), (1, 2, "x y", 7));
        assert_eq!((&read[0], &read[6]), (&Change::Progress(false), &Change::Draft(true)));
        assert!(matches!(&read[2], Change::Banner(Some(banner)) if banner.fallback == "CX2" && banner.preferred));
        assert_eq!(read[9..13], [Change::Banner(None), Change::Age(None), Change::Tags(None), Change::Workflow(None)]);
    }
}
