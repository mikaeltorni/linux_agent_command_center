//! Follows the terminals and keeps their outlines up to date.

use super::commands::{Change, Command, parse};
use super::display::{Display, Input};
use super::frame::{Frame, Wanted};
use super::label_window::Scene;
use super::layout::{Area, jumped};
use super::pace::{Pace, ShellPause, refresh_seconds};
use super::ready::ReadyJournal;
use super::rename::{Renamer, request_review};
use super::summaries::Summaries;
use crate::cli_windows::{Row, ids};
use crate::window_select::grid::{Tile, assign_monitors, numbers};
use crate::window_select::index::state_dir;
use crate::window_snapshot::{Reader, WindowState};
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashMap};
use std::io::Read;
use std::time::{Duration, Instant};

/// Terminals at rest are drawn again this often, for clocks and progress.
const SETTLED: f64 = 0.25;
const PAUSED: f64 = 0.1;
const SHORTEST: f64 = 0.001;
/// A failed window number is asked for again after this time.
const RETRY: Duration = Duration::from_secs(2);
const ALL_DESKTOPS: u32 = u32::MAX;

/// Position of a terminal: workspace and area.
type Place = (Option<u32>, Area);
/// What a pass over all terminals saw.
type Seen = (Option<u32>, Option<u32>, Vec<(String, Option<Place>)>);
/// Everything that changes how a terminal at rest looks.
type Settled = (WindowState, Option<u32>, Option<u32>, Option<i64>, Option<usize>, bool);

/// The outline helper.
pub struct App {
    display: Display,
    reader: Reader,
    wanted: HashMap<String, Wanted>,
    frames: BTreeMap<String, Frame>,
    settled: HashMap<String, (Settled, f64)>,
    journal: ReadyJournal,
    summaries: Summaries,
    renamer: Renamer,
    pause: ShellPause,
    started: Instant,
    /// Published terminals with their numbers and whether they work.
    ids: Vec<(String, bool)>,
    ids_failed: Option<Instant>,
    index: Value,
}

impl App {
    /// Connect to the display.
    ///
    /// Parameters: none; reads the environment.
    /// Returns: the helper, or why the display cannot be used.
    pub fn open() -> Result<Self, String> {
        let display = Display::open()?;
        Ok(Self {
            reader: Reader::open().map_err(|error| error.to_string())?,
            renamer: Renamer::new(&display),
            display,
            wanted: HashMap::new(),
            frames: BTreeMap::new(),
            settled: HashMap::new(),
            journal: ReadyJournal::standard(),
            summaries: Summaries::start(),
            pause: ShellPause::default(),
            started: Instant::now(),
            ids: Vec::new(),
            ids_failed: None,
            index: Value::Null,
        })
    }

    /// Read steady time.
    ///
    /// Parameters: self - helper.
    /// Returns: seconds since the start.
    fn now(&self) -> f64 {
        self.started.elapsed().as_secs_f64()
    }

    /// Follow the commands on standard input until it ends.
    ///
    /// Parameters: self - helper.
    /// Returns: nothing, or a lost connection.
    pub fn run(mut self) -> Result<(), String> {
        let full = refresh_seconds();
        let mut pace: Pace<Seen> = Pace::new(full);
        let (mut interval, mut last, mut changed) = (full, f64::NEG_INFINITY, false);
        let mut buffer: Vec<u8> = Vec::new();
        loop {
            let now = self.now();
            let due = now - last >= interval;
            if self.pause.active || due {
                self.pause.update(self.display.manager_ready(), now);
            }
            if !self.pause.active {
                if let Some(end) = buffer.iter().rposition(|byte| *byte == b'\n') {
                    let lines: Vec<u8> = buffer.drain(..=end).collect();
                    for command in String::from_utf8_lossy(&lines).lines().filter_map(parse) {
                        if command == Command::Quit {
                            self.renamer.close(&self.display);
                            return Ok(());
                        }
                        self.apply(command);
                        changed = true;
                    }
                }
                self.inputs();
                if due || changed {
                    pace.seen(self.pass()?, now);
                    (last, changed) = (now, false);
                }
                interval = pace.interval(now, self.renamer.active());
            }
            let rest = if self.pause.active { PAUSED } else { (interval - (self.now() - last)).max(SHORTEST) };
            if !read_waiting(&mut buffer, rest) {
                self.renamer.close(&self.display);
                return Ok(());
            }
        }
    }

    /// Apply one command.
    ///
    /// Parameters: self - helper; command - any command but `Quit`.
    /// Returns: None.
    fn apply(&mut self, command: Command) {
        let Command::Change { note, change } = command else {
            for (_, frame) in std::mem::take(&mut self.frames) {
                frame.destroy(&self.display);
            }
            self.wanted.clear();
            self.settled.clear();
            return;
        };
        self.settled.remove(&note);
        if change == Change::Remove {
            self.wanted.remove(&note);
            if let Some(frame) = self.frames.remove(&note) {
                frame.destroy(&self.display);
            }
            return;
        }
        let wanted = self.wanted.entry(note.clone()).or_default();
        match change {
            Change::Border(border) => {
                wanted.border = Some(border);
                self.frames.entry(note.clone()).or_insert_with(|| Frame::new(&note, &self.journal));
            }
            Change::Banner(banner) => wanted.banner = banner,
            Change::Age(age) => wanted.age = age,
            Change::Tags(tags) => wanted.tags = tags,
            Change::Workflow(plan) => wanted.plan = plan,
            Change::Progress(working) => wanted.working = Some(working),
            Change::Draft(draft) => wanted.draft = draft,
            Change::Remove => {}
        }
    }

    /// Handle waiting clicks and keys.
    ///
    /// Parameters: self - helper.
    /// Returns: None.
    fn inputs(&mut self) {
        let windows = self.frames.keys().filter_map(|note| Some(self.wanted.get(note)?.border.as_ref()?.window)).collect();
        self.renamer.grab(&self.display, windows);
        for input in self.display.inputs() {
            match &input {
                Input::Click(window) => {
                    for (note, frame) in &mut self.frames {
                        if frame.age.owns_click(*window) {
                            request_review(note);
                        } else if frame.panel.owns_click(*window) {
                            frame.panel.toggle();
                        }
                    }
                }
                Input::Key { window, .. } => {
                    let owns = |note: &&String| {
                        let border = self.wanted.get(*note).and_then(|wanted| wanted.border.as_ref());
                        border.is_some_and(|border| u64::from(border.window) == *window)
                    };
                    let note = self.frames.keys().find(owns).cloned();
                    self.renamer.press(&self.display, &input, note.as_deref());
                }
            }
        }
    }

    /// Update all terminals; a second time when one jumped, so nothing trails behind.
    ///
    /// Parameters: self - helper.
    /// Returns: what was seen, or a lost connection.
    fn pass(&mut self) -> Result<Seen, String> {
        let (mut seen, moved) = self.place_all()?;
        if moved {
            seen = self.place_all()?.0;
        }
        self.display.flush();
        Ok(seen)
    }

    /// Update all terminals once.
    ///
    /// Parameters: self - helper.
    /// Returns: what was seen and whether a terminal jumped, or a lost connection.
    fn place_all(&mut self) -> Result<(Seen, bool), String> {
        let notes: Vec<(String, u32)> = self
            .frames
            .keys()
            .filter_map(|note| Some((note.clone(), self.wanted.get(note)?.border.as_ref()?.window)))
            .collect();
        let focus = self.display.focused().map(|window| window as u32);
        let windows: Vec<u32> = notes.iter().map(|(_, window)| *window).chain(focus).collect();
        // Own new windows must be known before the other connection lists them.
        self.display.flush();
        let mut states = self.reader.read(&windows).map_err(|error| error.to_string())?;
        let focus = focus.and_then(|_| states.pop()).and_then(|state| state.toplevel);
        let desktop = self.display.desktop();
        let places: Vec<(String, Option<Place>)> =
            notes.iter().zip(&states).map(|((note, _), state)| (note.clone(), place(state))).collect();
        self.number(&places, &notes);
        self.identify(&places);
        let mut moved = false;
        for (((note, window), state), (_, place)) in notes.iter().zip(states).zip(&places) {
            if self.pause.update(self.display.manager_ready(), self.now()) {
                break;
            }
            moved |= self.place_one(note, *window, state, *place, desktop, focus);
        }
        Ok(((desktop, focus, places), moved))
    }

    /// Update one terminal.
    ///
    /// Parameters: self - helper; note - terminal; window - its window; state - window state; place - its position;
    /// desktop - shown workspace; focus - frame with the keyboard.
    /// Returns: true when it jumped.
    fn place_one(&mut self, note: &str, window: u32, state: WindowState, place: Option<Place>, desktop: Option<u32>, focus: Option<u32>) -> bool {
        let (Some(frame), Some(wanted)) = (self.frames.get_mut(note), self.wanted.get(note)) else { return false };
        let Some(border) = &wanted.border else { return false };
        let now = self.started.elapsed().as_secs_f64();
        let editing = self.renamer.shown_on(note);
        let key = (state, desktop, focus, frame.display_id, frame.badge, frame.panel.collapsed());
        if frame.pulsing() || editing {
            self.settled.remove(note);
        } else if self.settled.get(note).is_some_and(|(known, until)| *known == key && now < *until) {
            return false;
        } else {
            self.settled.insert(note.into(), (key.clone(), now + SETTLED));
        }
        let state = key.0;
        let shown = |own: u32| own == ALL_DESKTOPS || desktop.is_none_or(|desktop| own == desktop);
        let Some((_, area)) = place.filter(|(own, _)| own.is_none_or(shown) && !state.hidden) else {
            if editing && place.is_some() && state.hidden {
                self.renamer.close(&self.display);
            }
            frame.hide(&self.display);
            return false;
        };
        let parent = state.toplevel.zip(state.toplevel_geometry).map(|(top, (x, y, width, height))| (top.into(), Area { x, y, width, height }));
        let scene = Scene {
            display: &self.display,
            frame: area,
            thickness: border.thickness,
            parent,
            siblings: &state.toplevel_children,
            now: crate::clock::now_micros() as f64 / 1e6,
        };
        let size = if state.toplevel == Some(window) { state.toplevel_geometry } else { state.geometry };
        let moved = jumped(frame.area(), Some(area)) && frame.area().is_some();
        let focused = focus.is_some() && focus == state.toplevel;
        let client = size.map(|(_, _, width, height)| (width, height));
        frame.place(&scene, wanted, border, client, focused, now, &mut self.journal, &self.summaries);
        if editing {
            self.renamer.paint(&scene);
        }
        moved
    }

    /// Give the terminals of each workspace their badges and publish them.
    ///
    /// Parameters: self - helper; places - terminals; notes - their windows.
    /// Returns: None.
    fn number(&mut self, places: &[(String, Option<Place>)], notes: &[(String, u32)]) {
        let tile = |(note, place): &(String, Option<Place>)| {
            place.map(|(desktop, area)| Tile { key: note.clone(), desktop: desktop.map(i64::from), area: grid_area(area), monitor: None, order: None })
        };
        let mut tiles: Vec<Tile> = places.iter().filter_map(tile).collect();
        assign_monitors(&mut tiles, &self.display.monitors().into_iter().map(grid_area).collect::<Vec<_>>());
        let badges = numbers(&tiles);
        for (note, frame) in &mut self.frames {
            frame.badge = badges.get(note.as_str()).copied();
        }
        let windows: HashMap<&str, u32> = notes.iter().map(|(note, window)| (note.as_str(), *window)).collect();
        let row = |tile: &Tile, moving: bool| {
            let key = tile.key.as_str();
            let mut row = json!({ "note_id": key, "number": badges[key], "x11_id": windows[key], "desktop": tile.desktop, "monitor": tile.monitor });
            if moving {
                for (name, value) in [("x", tile.area.x), ("y", tile.area.y), ("width", tile.area.width), ("height", tile.area.height)] {
                    row[name] = value.into();
                }
            }
            row
        };
        let index: Value = tiles.iter().map(|tile| row(tile, false)).collect();
        if index == self.index {
            return;
        }
        let rows: Vec<Value> = tiles.iter().map(|tile| row(tile, true)).collect();
        let path = state_dir().join("outline_window_index.json");
        if let Err(error) = crate::atomic_file::write(&path, &json!({ "windows": rows }).to_string(), 0o600) {
            eprintln!("WARNING window numbers not published path={}: {error}", path.display());
        }
        self.index = index;
    }

    /// Give new terminals their permanent numbers and publish them.
    ///
    /// Parameters: self - helper; places - terminals.
    /// Returns: None.
    fn identify(&mut self, places: &[(String, Option<Place>)]) {
        let working = |note: &str| self.wanted.get(note).and_then(|wanted| wanted.working).unwrap_or(true);
        let present: Vec<(String, bool)> =
            places.iter().filter(|(_, place)| place.is_some()).map(|(note, _)| (note.clone(), working(note))).collect();
        if present == self.ids || self.ids_failed.is_some_and(|at| at.elapsed() < RETRY) {
            return;
        }
        let rows = places.iter().filter_map(|(note, place)| {
            let (desktop, area) = (*place)?;
            let row = json!({ "note_id": note, "desktop": desktop, "x": area.x, "y": area.y, "in_progress": working(note) });
            Some(row.as_object()?.clone())
        });
        let folder = state_dir();
        let numbered = match ids::assign(rows.collect::<Vec<Row>>(), &folder) {
            Ok(numbered) => numbered,
            Err(error) => {
                eprintln!("WARNING window numbers unavailable: {error}");
                self.ids_failed = Some(Instant::now());
                return;
            }
        };
        let known: HashMap<&str, i64> =
            numbered.iter().filter_map(|row| Some((row["instance_id"].as_str()?, row["display_id"].as_i64()?))).collect();
        for (note, frame) in &mut self.frames {
            frame.display_id = known.get(note.as_str()).copied();
        }
        if let Err(error) = ids::publish(&numbered, &ids::path(&folder)) {
            eprintln!("WARNING window numbers not published: {error}");
        }
        (self.ids, self.ids_failed) = (present, None);
    }
}

/// Find a terminal's position with its title bar and border.
///
/// Parameters: state - window state.
/// Returns: workspace and area, or nothing when the window is gone.
fn place(state: &WindowState) -> Option<Place> {
    let (x, y, width, height) = state.client_box?;
    let extent = |at: usize| if state.extents.len() < 4 { 0 } else { state.extents[at] as i32 };
    let [left, right, top, bottom] = [0, 1, 2, 3].map(extent);
    let size = |inner: i32, before: i32, after: i32| (inner.max(1) + before + after).max(1);
    let area = Area { x: x - left, y: y - top, width: size(width, left, right), height: size(height, top, bottom) };
    Some((state.desktop.first().copied(), area))
}

/// Convert an area for the window grid.
///
/// Parameters: area - desktop area.
/// Returns: the same area.
fn grid_area(area: Area) -> crate::window_select::grid::Area {
    [area.x, area.y, area.width, area.height].map(i64::from).into()
}

/// Wait for input and read what is there.
///
/// Parameters: buffer - unread input, extended here; seconds - longest wait.
/// Returns: false when standard input ended.
fn read_waiting(buffer: &mut Vec<u8>, seconds: f64) -> bool {
    let mut waiting = libc::pollfd { fd: 0, events: libc::POLLIN, revents: 0 };
    // SAFETY: the pointer names one valid entry.
    let ready = unsafe { libc::poll(&mut waiting, 1, (seconds * 1000.0).ceil() as i32) };
    if ready <= 0 {
        return true;
    }
    let mut chunk = [0; 4096];
    // SAFETY: standard input stays open and is not closed here.
    let mut input = std::mem::ManuallyDrop::new(unsafe { <std::fs::File as std::os::fd::FromRawFd>::from_raw_fd(0) });
    match input.read(&mut chunk) {
        Ok(0) => false,
        Ok(size) => {
            buffer.extend_from_slice(&chunk[..size]);
            true
        }
        Err(error) => error.kind() == std::io::ErrorKind::Interrupted,
    }
}
