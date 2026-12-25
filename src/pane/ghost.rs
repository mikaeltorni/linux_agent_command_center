//! Turn a styled tmux capture into plain text without suggested input.

use super::patterns as p;
use crate::pytext::{is_space, strip};

/// How a character is drawn.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Style {
    faint: bool,
    inverse: bool,
}

impl Style {
    /// Apply one style sequence.
    ///
    /// Parameters: self - current style; codes - text between `ESC[` and `m`.
    /// Returns: None.
    fn apply(&mut self, codes: &str) {
        let codes: Vec<&str> = codes.split(';').collect();
        let mut index = 0;
        while let Some(&code) = codes.get(index) {
            index += 1;
            match code {
                // Colour arguments follow; a 2 among them does not mean faint.
                "38" | "48" | "58" => match codes.get(index) {
                    Some(&"5") => index += 2,
                    Some(&"2") => index += 4,
                    _ => {}
                },
                "" | "0" => *self = Self::default(),
                "2" => self.faint = true,
                "22" => self.faint = false,
                "7" => self.inverse = true,
                "27" => self.inverse = false,
                _ => {}
            }
        }
    }
}

/// One screen row: its text and the style of each character.
struct Row {
    text: String,
    styles: Vec<Style>,
}

/// Read the rows of a styled capture.
///
/// Parameters: styled - output of `tmux capture-pane -e`.
/// Returns: the rows; styles carry over line breaks as in tmux.
fn rows(styled: &str) -> Vec<Row> {
    let mut style = Style::default();
    let read = |line: &str| {
        let mut row = Row { text: String::new(), styles: Vec::new() };
        let mut add = |chunk: &str, style: Style| {
            row.text.push_str(chunk);
            row.styles.extend(chunk.chars().map(|_| style));
        };
        let mut position = 0;
        for escape in p::ESCAPE.captures_iter(line) {
            let whole = escape.get(0).expect("a match has a range");
            add(&line[position..whole.start()], style);
            position = whole.end();
            if let Some(codes) = escape.name("sgr") {
                style.apply(codes.as_str());
            }
        }
        add(&line[position..], style);
        row
    };
    styled.split('\n').map(read).collect()
}

/// Find where suggested text starts at the end of a row.
///
/// Parameters: row - one screen row.
/// Returns: byte position of the suggestion, or None without one.
fn suggestion_start(row: &Row) -> Option<usize> {
    let characters: Vec<(usize, char)> = row.text.char_indices().collect();
    let typed = |&(_, character): &(usize, char)| !is_space(character);
    let end = characters.iter().rposition(typed)? + 1;
    let mut start = end;
    while start > 0 && (row.styles[start - 1].faint || is_space(characters[start - 1].1)) {
        start -= 1;
    }
    if !row.styles[start..end].iter().any(|style| style.faint) {
        return None;
    }
    // The block cursor sits on the first suggested character.
    if start > 0 && row.styles[start - 1].inverse && row.styles[start].faint {
        start -= 1;
    }
    Some(characters[start].0)
}

/// Remove styling, and the faint suggestion in the bottom text box.
///
/// Parameters: styled - output of `tmux capture-pane -e`.
/// Returns: plain text; faint text outside the text box stays.
pub fn without_suggestion(styled: &str) -> String {
    let mut rows = rows(styled);
    let prompt = rows.iter().rposition(|row| p::STYLED_PROMPT.is_match(&row.text));
    for (offset, row) in rows.iter_mut().skip(prompt.unwrap_or(usize::MAX)).enumerate() {
        if strip(&row.text).is_empty() || p::RULE.is_match(&row.text) {
            break;
        }
        // A long suggestion wraps onto rows that are faint throughout.
        match suggestion_start(row) {
            Some(start) if offset == 0 || strip(&row.text[..start]).is_empty() => {
                row.text.truncate(start);
            }
            _ => break,
        }
    }
    rows.into_iter().map(|row| row.text).collect::<Vec<_>>().join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Suggested text goes, while typed text and faint output stay.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn removes_only_the_suggestion() {
        let styled = "\u{1b}[2mold\u{1b}[0m\n❯ fix \u{1b}[7mt\u{1b}[0;2mhe bug\u{1b}[0m\n";
        assert_eq!(without_suggestion(styled), "old\n❯ fix \n");
    }

    /// A 2 inside a colour is not the faint code.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn colours_are_not_faint() {
        assert_eq!(without_suggestion("> \u{1b}[38;2;1;2;3mtyped\u{1b}[0m"), "> typed");
    }
}
