//! Edits a terminal title and its task category from key presses.

use super::glow::Rgb;

/// Task categories with their colors, in the order of the Alt+number keys.
pub const CATEGORIES: [(&str, Rgb); 10] = [
    ("feature", [0x4a, 0xde, 0x80]),
    ("bugfix", [0xf8, 0x71, 0x71]),
    ("docs", [0x60, 0xa5, 0xfa]),
    ("query", [0x22, 0xd3, 0xee]),
    ("config", [0xfb, 0xbf, 0x24]),
    ("refactor", [0xc0, 0x84, 0xfc]),
    ("test", [0xf4, 0x72, 0xb6]),
    ("prompt", [0x2d, 0xd4, 0xbf]),
    ("other", [0xcb, 0xd5, 0xe1]),
    ("performance", [0x38, 0xbd, 0xf8]),
];
pub(crate) const HOTKEYS: usize = 9;
const LENGTH: usize = 180;
const HINT: &str = "No Alt+number: AI picks the category from the new title and this session's context";

/// What a key press asks for.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Action {
    Edit,
    Save,
    Cancel,
}

/// Title being edited.
#[derive(Default)]
pub struct Editor {
    text: Vec<char>,
    cursor: usize,
    /// Other end of the selection.
    anchor: Option<usize>,
    /// Chosen category, empty to let AI choose.
    pub category: &'static str,
}

impl Editor {
    /// Edit a title with the cursor at its end.
    ///
    /// Parameters: title - current title.
    /// Returns: the editor.
    pub fn new(title: &str) -> Self {
        let text: Vec<char> = title.chars().collect();
        Self { cursor: text.len(), text, ..Self::default() }
    }

    /// Read the title.
    ///
    /// Parameters: self - editor.
    /// Returns: the text.
    pub fn title(&self) -> String {
        self.text.iter().collect()
    }

    /// Apply a key press.
    ///
    /// Parameters: self - editor; key - key name such as `Ctrl+left`; typed - text of the key.
    /// Returns: what to do next.
    pub fn press(&mut self, key: &str, typed: &str) -> Action {
        let mut base = key.to_lowercase();
        let mut held = |name: &str| {
            let found = base.contains(name);
            base = base.replace(name, "");
            found
        };
        let (ctrl, alt, shift) = (held("ctrl+"), held("alt+"), held("shift+"));
        let word = ctrl || alt;
        let end = self.text.len();
        let target = match base.as_str() {
            "return" | "kp_enter" => return Action::Save,
            "escape" => return Action::Cancel,
            "left" if word => Some(self.word_left()),
            "left" => Some(self.cursor.saturating_sub(1)),
            "b" if alt => Some(self.word_left()),
            "right" if word => Some(self.word_right()),
            "right" => Some(end.min(self.cursor + 1)),
            "f" if alt => Some(self.word_right()),
            "home" => Some(0),
            "a" if ctrl => Some(0),
            "end" => Some(end),
            "e" if ctrl => Some(end),
            _ => None,
        };
        if let Some(target) = target {
            self.anchor = if shift { self.anchor.or(Some(self.cursor)) } else { None };
            self.cursor = target;
            return Action::Edit;
        }
        let cursor = self.cursor;
        let removed = match base.as_str() {
            "backspace" if ctrl => Some(self.word_left()..cursor),
            "w" if ctrl => Some(self.word_left()..cursor),
            "backspace" => Some(cursor.saturating_sub(1)..cursor),
            "delete" if ctrl => Some(cursor..self.word_right()),
            "delete" => Some(cursor..end.min(cursor + 1)),
            "u" if ctrl => Some(0..cursor),
            "k" if ctrl => Some(cursor..end),
            _ => None,
        };
        if let Some(range) = removed {
            let range = self.selection().map_or(range, |(low, high)| low..high);
            self.remove(range);
        } else if let Some(slot) = base.parse().ok().filter(|slot| alt && !ctrl && (1..=HOTKEYS).contains(slot)) {
            let picked = CATEGORIES[slot - 1].0;
            self.category = if self.category == picked { "" } else { picked };
        } else if !typed.is_empty() && !word && !typed.chars().any(char::is_control) {
            if let Some((low, high)) = self.selection() {
                self.remove(low..high);
            }
            let added: Vec<char> = typed.chars().take(LENGTH.saturating_sub(self.text.len())).collect();
            let after = self.cursor + added.len();
            self.text.splice(self.cursor..self.cursor, added);
            self.cursor = after;
        }
        Action::Edit
    }

    /// Remove part of the title.
    ///
    /// Parameters: self - editor; range - characters.
    /// Returns: None.
    fn remove(&mut self, range: std::ops::Range<usize>) {
        self.cursor = range.start;
        self.anchor = None;
        self.text.drain(range);
    }

    /// Read the selection.
    ///
    /// Parameters: self - editor.
    /// Returns: its first and last position, or nothing.
    fn selection(&self) -> Option<(usize, usize)> {
        let anchor = self.anchor.filter(|anchor| *anchor != self.cursor)?;
        Some((anchor.min(self.cursor), anchor.max(self.cursor)))
    }

    /// Find the start of the word before the cursor.
    ///
    /// Parameters: self - editor.
    /// Returns: its position.
    fn word_left(&self) -> usize {
        let space = |at: &usize| self.text[*at].is_whitespace();
        let end = (0..self.cursor).rev().find(|at| !space(at)).map_or(0, |at| at + 1);
        (0..end).rev().find(space).map_or(0, |at| at + 1)
    }

    /// Find the start of the word after the cursor.
    ///
    /// Parameters: self - editor.
    /// Returns: its position.
    fn word_right(&self) -> usize {
        let end = self.text.len();
        let space = |at: &usize| self.text[*at].is_whitespace();
        let gap = (self.cursor..end).find(space).unwrap_or(end);
        (gap..end).find(|at| !space(at)).unwrap_or(end)
    }

    /// Write the editor's label.
    ///
    /// Parameters: self - editor.
    /// Returns: the title with cursor and selection, and the keys.
    pub fn render(&self) -> String {
        eprintln!("self=<redacted editor>");
        let part = |from: usize, to: usize| self.text[from..to].iter().collect::<String>();
        let end = self.text.len();
        let title = match self.selection() {
            None => format!("{}▏{}", part(0, self.cursor), part(self.cursor, end)),
            Some((low, high)) if self.cursor == low => format!("{}▏▌{}▐{}", part(0, low), part(low, high), part(high, end)),
            Some((low, high)) => format!("{}▌{}▐▏{}", part(0, low), part(low, high), part(high, end)),
        };
        let result = format!("Rename: {title} · Enter saves · Esc cancels\n{}", category_choices(self.category));
        eprintln!("result=<redacted editor>");
        result
    }
}

/// Render the category picker shared by the outline and task-category requests.
/// Parameters: selected - category currently highlighted.
/// Returns: hotkey labels and the fallback explanation.
pub fn category_choices(selected: &str) -> String {
    eprintln!("selected=<redacted category>");
    let names = (1..).zip(CATEGORIES).map(|(slot, (name, _))| {
        let label = if slot <= HOTKEYS { format!("Alt+{slot} {name}") } else { name.to_string() };
        if name == selected { format!("[{label}]") } else { label }
    });
    let result = format!("{}\n{HINT}", names.collect::<Vec<_>>().join("  "));
    eprintln!("result={result}");
    result
}

/// Tell the user which category a saved title received.
///
/// Parameters: category - category, may be empty; source - who chose it; picked - category chosen by the user.
/// Returns: the text and its color.
pub fn notice(category: &str, source: &str, picked: &str) -> (String, Rgb) {
    let place = |name: &str| CATEGORIES.iter().position(|(known, _)| *known == name);
    let color = place(&category.trim().to_lowercase()).map_or([245; 3], |at| CATEGORIES[at].1);
    let text = match (category, source) {
        ("", _) => "Category: none".into(),
        (_, "manual") if !picked.is_empty() => {
            let key = place(picked).filter(|at| *at < HOTKEYS).map_or_else(String::new, |at| format!("Alt+{}", at + 1));
            format!("Category: {category} ({key})")
        }
        (_, "title") => format!("Category: {category} (named in the new title)"),
        _ => format!("Category: {category} (AI picked from the new title and session context)"),
    };
    (text, color)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Press keys in a new editor; `|` marks the cursor in the result.
    ///
    /// Parameters: title - start; keys - key names, a single letter is typed.
    /// Returns: the title with its cursor.
    fn press(title: &str, keys: &[&str]) -> String {
        let mut editor = Editor::new(title);
        for key in keys {
            let typed = if key.chars().count() == 1 { key } else { "" };
            assert_eq!(editor.press(key, typed), Action::Edit);
        }
        let mut text = editor.text.clone();
        text.insert(editor.cursor, '|');
        text.into_iter().collect()
    }

    /// Keys move, select and remove by letter, word and line.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn edits_text() {
        for (keys, expected) in [
            (&["x"][..], "one two ü x|"),
            (&["BackSpace"], "one two ü|"),
            (&["Ctrl+left"], "one two |ü "),
            (&["Ctrl+left", "Alt+b", "é"], "one é|two ü "),
            (&["Home", "Ctrl+right", "Delete"], "one |wo ü "),
            (&["Home", "Ctrl+delete"], "|two ü "),
            (&["Ctrl+w"], "one two |"),
            (&["Home", "Alt+f", "Ctrl+k"], "one |"),
            (&["Ctrl+left", "Ctrl+u"], "|ü "),
            (&["Ctrl+shift+left", "z"], "one two z|"),
            (&["Shift+home", "BackSpace"], "|"),
            (&["Home", "Left", "BackSpace"], "|one two ü "),
            (&["End", "Right", "Delete"], "one two ü |"),
            (&["Tab"], "one two ü |"),
        ] {
            assert_eq!(press("one two ü ", keys), expected, "{keys:?}");
        }
        assert_eq!(press(&"a".repeat(180), &["b"]).len(), 181);
    }

    /// Enter saves, Escape cancels, and Alt+number toggles the category.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn saves_and_picks_a_category() {
        let mut editor = Editor::new("ab");
        assert_eq!(editor.press("Return", "\r"), Action::Save);
        assert_eq!(editor.press("Escape", "\u{1b}"), Action::Cancel);
        editor.press("Alt+2", "2");
        assert_eq!((editor.category, editor.title().as_str()), ("bugfix", "ab"));
        assert!(editor.render().starts_with("Rename: ab▏ · Enter saves · Esc cancels\nAlt+1 feature  [Alt+2 bugfix]  Alt+3 docs"));
        editor.press("Alt+2", "2");
        editor.press("Shift+left", "");
        assert_eq!(editor.category, "");
        assert!(editor.render().contains("a▏▌b▐ · "));
    }

    /// The notice names who chose the category.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn explains_the_category() {
        assert_eq!(notice("", "", ""), ("Category: none".into(), [245; 3]));
        assert_eq!(notice("docs", "manual", "docs"), ("Category: docs (Alt+3)".into(), CATEGORIES[2].1));
        assert!(notice("test", "title", "").0.ends_with("(named in the new title)"));
        assert!(notice("test", "ai", "").0.contains("AI picked"));
    }
}
