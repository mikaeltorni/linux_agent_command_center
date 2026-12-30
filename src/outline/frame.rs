//! Draws the border and labels of one terminal.

use super::clock::LaunchClock;
use super::commands::Border;
use super::display::Display;
use super::glow::{self, ReadyGlow, Rgb};
use super::label_window::{Content, LabelWindow, OPACITY, PAD_X, PAD_Y, Scene, TEXT_COLOR};
use super::label::{self, Age, Banner};
use super::layout::{Align, Area, EDGES, strips};
use super::panel::Panel;
use super::ready::ReadyJournal;
use super::summaries::Summaries;
use super::xlib::Window;
use crate::window_select::index::state_dir;
use crate::workflow::{self, progress};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

const GAP: i32 = 6;
const PANEL_TOP: i32 = 62;
const DRAFT_WIDTH: i32 = 28;
const DRAFT_HEIGHT: i32 = 18;
/// Room for the buttons of the title bar.
const BUTTONS: i32 = 132;
const PLAN_RECHECK: Duration = Duration::from_secs(2);
/// Rate-limited terminals keep this border while they have the focus.
const RED: Rgb = [239, 68, 68];

type FileState = Vec<Option<(u64, i64, u64)>>;

/// Everything the publisher wants to see on a terminal.
#[derive(Default)]
pub struct Wanted {
    pub border: Option<Border>,
    pub banner: Option<Banner>,
    pub age: Option<Age>,
    pub tags: Option<Content>,
    pub plan: Option<PathBuf>,
    /// The agent works; nothing before the first report.
    pub working: Option<bool>,
    pub draft: bool,
}

/// Border as it was last drawn.
#[derive(Clone, PartialEq)]
struct Drawn {
    rects: [Area; 4],
    frame: Area,
    parent: Option<Window>,
    /// 0 without glow, 1 for an unread and 2 for a focused terminal.
    mode: u8,
    color: Rgb,
    opacity: f64,
}

/// Shown extra window of the title bar.
#[derive(Default)]
struct Extra {
    window: Window,
    /// Position, parent and text.
    shown: Option<(Area, Area, Option<Window>, String)>,
    dots: Option<[(f64, f64); 3]>,
}

/// One terminal.
pub struct Frame {
    note: String,
    strips: [Window; 4],
    drawn: Option<Drawn>,
    glow: ReadyGlow,
    index: LabelWindow,
    banner: LabelWindow,
    pub age: LabelWindow,
    tags: LabelWindow,
    pub panel: LabelWindow,
    number: Extra,
    draft: Extra,
    clock: LaunchClock,
    plan: Option<PathBuf>,
    checked: Option<(Instant, FileState)>,
    /// Number shared by all programs.
    pub display_id: Option<i64>,
    /// Badge on this workspace.
    pub badge: Option<usize>,
}

impl Frame {
    /// Prepare a terminal.
    ///
    /// Parameters: note - terminal; journal - saved glow states.
    /// Returns: the frame; windows are created when it is first shown.
    pub fn new(note: &str, journal: &ReadyJournal) -> Self {
        let buttons = std::env::var("ACC_OUTLINE_BUTTON_ZONE_PX").ok().and_then(|text| text.trim().parse().ok());
        let reserve = buttons.map_or(BUTTONS, |value: i32| value.max(0));
        let left = || LabelWindow::new(Align::Left { indent: 0 }, 0);
        Self {
            note: note.into(),
            strips: [0; 4],
            drawn: None,
            glow: journal.restore(note),
            index: left(),
            banner: left(),
            age: LabelWindow::new(Align::Right { reserve }, 0),
            tags: LabelWindow::new(Align::Right { reserve }, 0),
            panel: LabelWindow::new(Align::Right { reserve: 0 }, PANEL_TOP),
            number: Extra::default(),
            draft: Extra::default(),
            clock: LaunchClock::default(),
            plan: None,
            checked: None,
            display_id: None,
            badge: None,
        }
    }

    /// Tell whether the border is animated.
    ///
    /// Parameters: self - frame.
    /// Returns: true while it glows.
    pub fn pulsing(&self) -> bool {
        self.glow.started.is_some() || self.glow.focus_started.is_some()
    }

    /// Read the last drawn position.
    ///
    /// Parameters: self - frame.
    /// Returns: the terminal area, or nothing while hidden.
    pub fn area(&self) -> Option<Area> {
        self.drawn.as_ref().map(|drawn| drawn.frame)
    }

    /// Draw the terminal's outline.
    ///
    /// Parameters: self - frame; scene - terminal; wanted - contents; border - border; client - terminal size;
    /// focused - it has the keyboard; monotonic - steady seconds; journal, summaries - shared state.
    /// Returns: None.
    #[allow(clippy::too_many_arguments)]
    pub fn place(
        &mut self, scene: &Scene, wanted: &Wanted, border: &Border, client: Option<(i32, i32)>, focused: bool, monotonic: f64,
        journal: &mut ReadyJournal, summaries: &Summaries,
    ) {
        let Some(rects) = strips(scene.frame, border.thickness, false) else { return self.hide(scene.display) };
        self.glow.offer(&border.completion, scene.now);
        let strength = self.glow.sample(&border.completion, focused, monotonic, scene.now);
        journal.remember(&self.note, &self.glow);
        self.border(scene, border, rects, strength, focused);
        self.labels(scene, wanted, client, monotonic, summaries);
    }

    /// Draw the border.
    ///
    /// Parameters: self - frame; scene - terminal; border - wanted border; rects - strips at the edge;
    /// strength - glow, if any; focused - it has the keyboard.
    /// Returns: None.
    fn border(&mut self, scene: &Scene, border: &Border, mut rects: [Area; 4], strength: Option<f64>, focused: bool) {
        let display = scene.display;
        let red = focused && border.color == RED;
        let visible = !focused || strength.is_some() || red;
        if focused && visible {
            // The desktop draws its own focus border at the edge.
            let inset = border.thickness.max(4);
            let Area { x, y, width, height } = scene.frame;
            let inner = Area { x: x + inset, y: y + inset, width: width - 2 * inset, height: height - 2 * inset };
            rects = strips(inner, border.thickness, false).unwrap_or(rects);
        }
        let mode = if self.glow.focus_started.is_some() { 2 } else { u8::from(self.glow.started.is_some()) };
        let color = strength.map_or(border.color, |strength| glow::profile(strength, border.thickness as u32)[0]);
        let mut next = Drawn { rects, frame: scene.frame, parent: scene.parent_window(), mode, color, opacity: border.opacity };
        if !visible {
            if self.drawn.as_ref().is_none_or(|drawn| drawn.opacity != 0.0) {
                self.strips.iter().filter(|strip| **strip != 0).for_each(|strip| display.hide(*strip));
            }
            next.opacity = 0.0;
            self.drawn = Some(next);
            return;
        }
        let mut complete = true;
        for strip in &mut self.strips {
            if !display.exists(*strip, scene.siblings) {
                *strip = display.create(c"phrase-outline-strip", border.color, Some(border.opacity));
                complete = false;
            }
        }
        if complete && self.drawn.as_ref() == Some(&next) {
            return;
        }
        let shown = self.drawn.as_ref().filter(|drawn| complete && drawn.opacity != 0.0);
        let in_place = shown.is_some_and(|drawn| Drawn { color, opacity: next.opacity, ..drawn.clone() } == next);
        for (edge, strip) in self.strips.iter().enumerate() {
            let area = rects[edge];
            if !in_place {
                display.place(*strip, scene.inside(area), scene.parent_window(), color, border.opacity, None);
            } else if strength.is_none() {
                display.repaint(*strip, color, border.opacity);
            }
            if let Some(strength) = strength {
                display.glow(*strip, edge, area, strength);
            }
        }
        debug_assert_eq!(EDGES.len(), self.strips.len());
        self.drawn = Some(next);
    }

    /// Draw the labels and the workflow panel.
    ///
    /// Parameters: self - frame; scene - terminal; wanted - contents; client - terminal size;
    /// monotonic - steady seconds; summaries - feature descriptions.
    /// Returns: None.
    fn labels(&mut self, scene: &Scene, wanted: &Wanted, client: Option<(i32, i32)>, monotonic: f64, summaries: &Summaries) {
        self.index.set(self.badge.filter(|badge| *badge > 0).map(|badge| Content::Plain { text: badge.to_string(), color: TEXT_COLOR }));
        let badge = self.index.place(scene, None);
        self.banner.align = Align::Left { indent: if badge > 0 { badge + GAP } else { 0 } };
        self.banner.set(wanted.banner.clone().map(Content::Banner));
        self.banner.place(scene, None);
        self.title(scene, wanted, monotonic);
        self.age.set(wanted.age.as_ref().map(|age| Content::Age(self.clock.refresh(&state_dir().join("antigravity"), age))));
        let age = self.age.place(scene, None);
        let Align::Right { reserve } = self.age.align else { return };
        self.tags.align = Align::Right { reserve: reserve + age + if age > 0 { GAP } else { 0 } };
        self.tags.set(wanted.tags.clone());
        self.tags.place(scene, None);
        self.read_plan(wanted, summaries);
        let room = client.map(|(width, height)| {
            (width * 3 / 4, (height * 3 / 4).min(scene.frame.height - PANEL_TOP - 2 * scene.thickness))
        });
        match room {
            Some(_) => drop(self.panel.place(scene, room)),
            None => drop(self.panel.hide(scene.display)),
        }
    }

    /// Draw the terminal number and the typing dots beside the banner.
    ///
    /// Parameters: self - frame; scene - terminal; wanted - contents; monotonic - steady seconds.
    /// Returns: None.
    fn title(&mut self, scene: &Scene, wanted: &Wanted, monotonic: f64) {
        let display = scene.display;
        let index = self.index.area().map(|area| Area { x: area.x + area.width, width: 0, ..area });
        let anchor = self.banner.area().or(index);
        let account = self.banner.area().and(wanted.banner.as_ref()).and_then(|banner| {
            let text = banner.text(scene.now);
            let digits = text.strip_prefix("CX")?.bytes().take_while(u8::is_ascii_digit).count();
            (digits > 0).then(|| display.extent(&text[..2 + digits])).flatten()
        });
        let number = self.display_id.filter(|number| *number >= 0).zip(anchor).and_then(|(number, anchor)| {
            let text = number.to_string();
            let size = display.extent(&text)?;
            let x = (anchor.x + anchor.width).max(account.map_or(0, |account| anchor.x + PAD_X + account.width));
            Some((Area { x, y: anchor.y + PAD_Y, width: size.width.max(1), height: size.height }, size.ascent, text))
        });
        let box_of_number = number.as_ref().map(|(area, ..)| *area);
        match number {
            None => self.number.hide(display),
            Some((area, ascent, text)) => {
                let next = (area, scene.inside(area), scene.parent_window(), text);
                if self.number.renew(scene, c"phrase-outline-window-id", None) || self.number.shown.as_ref() != Some(&next) {
                    let shown = display.glyph(self.number.window, next.1, next.2, &next.3, ascent);
                    self.number.shown = shown.then_some(next);
                }
            }
        }
        let Some(beside) = box_of_number.or(anchor).filter(|_| wanted.draft) else { return self.draft.hide(display) };
        let row = anchor.unwrap_or(beside);
        let area = Area { x: beside.x + beside.width + GAP, y: row.y, width: DRAFT_WIDTH, height: row.height.max(DRAFT_HEIGHT) };
        let next = (area, scene.inside(area), scene.parent_window(), String::new());
        if self.draft.renew(scene, c"phrase-outline-strip", Some(OPACITY)) || self.draft.shown.as_ref() != Some(&next) {
            display.place(self.draft.window, next.1, next.2, label::BACKGROUND, OPACITY, None);
            self.draft.shown = Some(next);
            self.draft.dots = None;
        }
        let dots = glow::typing_dots(monotonic);
        if self.draft.dots != Some(dots) {
            display.dots(self.draft.window, area.width, area.height, &dots);
            self.draft.dots = Some(dots);
        }
    }

    /// Read the agent's plan when it changed, and at least every two seconds.
    ///
    /// Parameters: self - frame; wanted - contents; summaries - feature descriptions.
    /// Returns: None.
    fn read_plan(&mut self, wanted: &Wanted, summaries: &Summaries) {
        let Some(source) = &wanted.plan else {
            self.plan = None;
            return self.panel.set(None);
        };
        let plan = plan_file(source);
        let files = workflow::signature(&plan);
        let fresh = |(at, known): &(Instant, FileState)| at.elapsed() < PLAN_RECHECK && *known == files;
        if self.plan.as_ref() == Some(source) && self.checked.as_ref().is_some_and(fresh) {
            return;
        }
        self.plan = Some(source.clone());
        self.checked = Some((Instant::now(), files));
        let panel = plan_panel(source, summaries);
        self.panel.set(Some(Content::Panel(Box::new(panel))));
    }

    /// Hide everything.
    ///
    /// Parameters: self - frame; display - display.
    /// Returns: None.
    pub fn hide(&mut self, display: &Display) {
        if self.drawn.take().is_some() {
            self.strips.iter().filter(|strip| **strip != 0).for_each(|strip| display.hide(*strip));
        }
        for label in [&mut self.index, &mut self.banner, &mut self.age, &mut self.tags, &mut self.panel] {
            label.hide(display);
        }
        self.number.hide(display);
        self.draft.hide(display);
    }

    /// Remove all windows.
    ///
    /// Parameters: self - frame; display - display.
    /// Returns: None.
    pub fn destroy(mut self, display: &Display) {
        for label in [&mut self.index, &mut self.banner, &mut self.age, &mut self.tags, &mut self.panel] {
            label.destroy(display);
        }
        let extras = [self.number.window, self.draft.window];
        self.strips.iter().chain(&extras).filter(|window| **window != 0).for_each(|window| display.destroy(*window));
    }
}

impl Extra {
    /// Create the window when it is missing.
    ///
    /// Parameters: self - extra window; scene - terminal; name - window title; opacity - strength, if not solid.
    /// Returns: true when it is new.
    fn renew(&mut self, scene: &Scene, name: &std::ffi::CStr, opacity: Option<f64>) -> bool {
        if scene.display.exists(self.window, scene.siblings) {
            return false;
        }
        self.window = scene.display.create(name, [0; 3], opacity);
        self.shown = None;
        true
    }

    /// Hide the window.
    ///
    /// Parameters: self - extra window; display - display.
    /// Returns: None.
    fn hide(&mut self, display: &Display) {
        if self.shown.take().is_some() {
            display.hide(self.window);
        }
        self.dots = None;
    }
}

/// Read everything the panel of a plan shows.
///
/// Parameters: source - plan file or project folder; summaries - feature descriptions.
/// Returns: the panel, empty when there is no plan.
pub fn plan_panel(source: &Path, summaries: &Summaries) -> Panel {
    eprintln!("source=<plan> summaries=<private>");
    let plan = plan_file(source);
    let mut progress = progress::read(source);
    let folder = state_dir();
    let digest: String = Sha256::digest(source.to_string_lossy().as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect();
    let skills = read_json(folder.join(format!("session-skills/workflow-{digest}.json")));
    let words = |value: &Value| value.as_array().into_iter().flatten().filter_map(Value::as_str).map(String::from).collect();
    let mut panel = Panel { skills: words(&skills["names"]), ..Panel::default() };
    if !progress.tables.tasks.is_empty() {
        observe_session(&mut progress, &plan, &folder);
        let mut snapshot = read_json(folder.join("agent_status_snapshot.json"));
        let estimate = snapshot["workflow_estimates"][plan.to_string_lossy().as_ref()].take();
        if !["Complete", "Interrupted"].contains(&progress.ended.as_str()) {
            panel.estimate = estimate["label"].as_str().unwrap_or_default().into();
        }
        let forecasts = estimate["feature_estimates"].as_object().into_iter().flatten();
        panel.forecasts = forecasts.map(|(name, row)| (name.clone(), row["label"].as_str().unwrap_or_default().into())).collect();
        panel.summaries = summaries.read(&plan, &progress);
    }
    panel.progress = progress;
    eprintln!("result=<workflow panel>");
    panel
}

/// Match a tracked workflow to its published session, independent of title or checkout.
/// Parameters: progress - parsed plan, plan - assigned Markdown path, folder - ACC state directory.
/// Returns: None.
fn observe_session(progress: &mut progress::Progress, plan: &Path, folder: &Path) {
    eprintln!("progress=<workflow> plan=<path> folder=<state>");
    if progress.tables.models.contains_key("A1") && plan.parent() == Some(folder.join("workflow").as_path()) {
        let session = plan.file_stem().and_then(|id| id.to_str()).unwrap_or_default();
        let status = read_json(folder.join("model_status_bar.json"));
        let mut agents = status["providers"].as_array().into_iter().flatten()
            .flat_map(|provider| provider["agents"].as_array().into_iter().flatten());
        if let Some(row) = agents.find(|row| row["session_id"] == session) {
            progress.observe_parent(
                row["kind"].as_str().unwrap_or_default(),
                row["model"].as_str().unwrap_or_default(),
                row["reasoning_effort"].as_str().unwrap_or_default(),
            );
        }
    }
    eprintln!("None");
}

/// Name the plan file of a session.
///
/// Parameters: source - plan file or project folder.
/// Returns: the plan file.
fn plan_file(source: &Path) -> PathBuf {
    if source.extension().is_some_and(|kind| kind == "md") { source.to_path_buf() } else { source.join("tmp/workflow.md") }
}

/// Read a JSON file.
///
/// Parameters: path - file.
/// Returns: its value, null when it is missing or damaged.
fn read_json(path: PathBuf) -> Value {
    std::fs::read_to_string(path).ok().and_then(|text| serde_json::from_str(&text).ok()).unwrap_or_default()
}
