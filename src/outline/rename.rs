//! Renames a terminal in place: F2 opens the editor, Enter saves through the session registry.

use super::display::{Display, Input};
use super::editor::{Action, Editor, notice};
use super::glow::Rgb;
use super::label_window::{Content, LabelWindow, Scene};
use super::layout::Align;
use crate::window_select::index::state_dir;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::mpsc::{self, Receiver, TryRecvError};
use std::time::{Duration, Instant};

const TEXT_COLOR: Rgb = [245; 3];
const NOTICE_FOR: Duration = Duration::from_millis(2500);
const SHIFT: u32 = 1;
/// Caps Lock and Num Lock do not matter for the keys.
const LOCKS: [u32; 4] = [0, 2, 16, 18];

/// What the label shows.
enum State {
    Closed,
    Edit { session: String, editor: Editor },
    /// The title is being saved; holds the category chosen by the user.
    Save { answer: Receiver<Option<(String, String)>>, picked: &'static str },
    Notice { text: String, color: Rgb, until: Instant },
}

/// Title editor shared by all terminals.
pub struct Renamer {
    rename_key: i32,
    review_key: i32,
    grabbed: HashSet<u32>,
    /// Terminal that shows the editor.
    note: String,
    state: State,
    label: LabelWindow,
}

impl Renamer {
    /// Prepare the editor.
    ///
    /// Parameters: display - display.
    /// Returns: the closed editor.
    pub fn new(display: &Display) -> Self {
        Self {
            rename_key: display.key_code(c"F2"),
            review_key: display.key_code(c"F3"),
            grabbed: HashSet::new(),
            note: String::new(),
            state: State::Closed,
            label: LabelWindow::new(Align::Left { indent: 0 }, 32),
        }
    }

    /// Tell whether a terminal shows the editor.
    ///
    /// Parameters: self - editor; note - terminal.
    /// Returns: true when it does.
    pub fn shown_on(&self, note: &str) -> bool {
        self.active() && self.note == note
    }

    /// Tell whether the editor is open.
    ///
    /// Parameters: self - editor.
    /// Returns: true while it shows anything.
    pub fn active(&self) -> bool {
        !matches!(self.state, State::Closed)
    }

    /// Receive F2 and F3 in exactly the shown terminals.
    ///
    /// Parameters: self - editor; display - display; windows - terminals.
    /// Returns: None.
    pub fn grab(&mut self, display: &Display, windows: HashSet<u32>) {
        let review = self.review_key != 0 && self.review_key != self.rename_key;
        for window in windows.difference(&self.grabbed) {
            display.grab_key((*window).into(), self.rename_key, &LOCKS.map(|lock| [lock, lock | SHIFT]).concat());
            if review {
                display.grab_key((*window).into(), self.review_key, &LOCKS);
            }
        }
        for window in self.grabbed.difference(&windows) {
            display.grab_key((*window).into(), self.rename_key, &[]);
            if review {
                display.grab_key((*window).into(), self.review_key, &[]);
            }
        }
        self.grabbed = windows;
    }

    /// Handle a key.
    ///
    /// Parameters: self - editor; display - display; input - key event; note - terminal of its window, if any.
    /// Returns: None.
    pub fn press(&mut self, display: &Display, input: &Input, note: Option<&str>) {
        let Input::Key { window, state, name, text } = input else { return };
        if let State::Edit { session, editor } = &mut self.state {
            match editor.press(name, text) {
                Action::Edit => {}
                Action::Save if !editor.title().trim().is_empty() => {
                    let answer = save(session, &editor.title(), editor.category);
                    self.state = State::Save { answer, picked: editor.category };
                    display.grab_keyboard(None);
                }
                _ => self.close(display),
            }
            return;
        }
        let Some(note) = note else { return };
        match name.rsplit('+').next().map(str::to_lowercase).as_deref() {
            Some("f2") if !matches!(self.state, State::Save { .. }) => {
                let Some((session, title)) = session(note) else { return };
                if display.grab_keyboard(Some(*window)) {
                    let editor = Editor::new(if state & SHIFT != 0 { "" } else { &title });
                    self.note = note.into();
                    self.state = State::Edit { session, editor };
                }
            }
            Some("f3") if LOCKS.contains(state) => request_review(note),
            _ => {}
        }
    }

    /// Draw the editor on its terminal.
    ///
    /// Parameters: self - editor; scene - that terminal.
    /// Returns: None.
    pub fn paint(&mut self, scene: &Scene) {
        if let State::Save { answer, picked } = &self.state {
            let result = match answer.try_recv() {
                Err(TryRecvError::Empty) => None,
                Ok(Some((category, source))) => Some(notice(&category, &source, picked)),
                _ => Some(("The title was not saved".into(), TEXT_COLOR)),
            };
            if let Some((text, color)) = result {
                self.state = State::Notice { text, color, until: Instant::now() + NOTICE_FOR };
            }
        }
        let (text, color) = match &self.state {
            State::Edit { editor, .. } => (editor.render(), TEXT_COLOR),
            State::Save { .. } => ("Saving the title…".into(), TEXT_COLOR),
            State::Notice { text, color, until } if Instant::now() < *until => (text.clone(), *color),
            State::Notice { .. } | State::Closed => return self.close(scene.display),
        };
        self.label.set(Some(Content::Plain { text, color }));
        self.label.place(scene, None);
    }

    /// Close the editor without saving.
    ///
    /// Parameters: self - editor; display - display.
    /// Returns: None.
    pub fn close(&mut self, display: &Display) {
        if matches!(self.state, State::Edit { .. }) {
            display.grab_keyboard(None);
        }
        self.state = State::Closed;
        self.label.destroy(display);
    }
}

/// Find the saved session of a terminal.
///
/// Parameters: note - terminal.
/// Returns: its ID and title, or nothing when it is unknown or ambiguous.
fn session(note: &str) -> Option<(String, String)> {
    let text = std::fs::read_to_string(state_dir().join("sessions/registry.json")).ok()?;
    let document: Value = serde_json::from_str(&text).ok()?;
    let owns = |row: &&Value| [&row["id"], &row["tmux_name"], &row["launch_env"]["KBW_IN_PROGRESS_NOTE_ID"]].iter().any(|name| **name == note);
    let mut rows = document["sessions"].as_object()?.values().filter(owns);
    let row = rows.next().filter(|_| rows.next().is_none())?;
    Some((row["id"].as_str()?.into(), row["summary"].as_str().unwrap_or_default().into()))
}

/// Save a title without stopping the outlines; choosing a category may take seconds.
///
/// Parameters: session - session ID; title - new title; category - chosen category, may be empty.
/// Returns: receiver of the category and who chose it, or nothing after a failure.
fn save(session: &str, title: &str, category: &str) -> Receiver<Option<(String, String)>> {
    let request = json!({ "session": session, "title": title, "category": category }).to_string();
    let (sender, receiver) = mpsc::channel();
    std::thread::spawn(move || {
        let run = || -> Option<(String, String)> {
            // The registry, tmux titles and the taskbar still belong to the Python programs.
            let mut child =
                Command::new("python3").args(["-m", "summary_rename"]).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().ok()?;
            child.stdin.take()?.write_all(request.as_bytes()).ok()?;
            let output = child.wait_with_output().ok().filter(|output| output.status.success())?;
            let answer: Value = serde_json::from_slice(&output.stdout).ok()?;
            Some((answer["category"].as_str()?.into(), answer["category_source"].as_str().unwrap_or_default().into()))
        };
        let result = run();
        if result.is_none() {
            eprintln!("WARNING title not saved");
        }
        let _ = sender.send(result);
    });
    receiver
}

/// Ask the terminal review window to show a terminal.
///
/// Parameters: note - terminal.
/// Returns: None; nothing happens while the review window is not running.
pub fn request_review(note: &str) {
    use std::os::linux::net::SocketAddrExt;
    use std::os::unix::ffi::OsStrExt;
    use std::os::unix::net::{SocketAddr, UnixDatagram};
    // SAFETY: getuid has no preconditions.
    let user = unsafe { libc::getuid() };
    let folder = std::env::var_os("XDG_RUNTIME_DIR").unwrap_or_else(|| format!("/run/user/{user}").into());
    let digest: String = Sha256::digest(folder.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect();
    let send = || {
        let address = SocketAddr::from_abstract_name(format!("acc-terminal-review-{digest}"))?;
        let socket = UnixDatagram::unbound()?;
        socket.set_nonblocking(true)?;
        socket.send_to_addr(note.as_bytes(), &address)
    };
    if let Err(error) = send() {
        eprintln!("WARNING review not opened note={note}: {error}");
    }
}
