//! Reads the line commands that the status publisher sends to the outline helper.

use super::glow::Rgb;
use super::label::{Age, Banner, Mode};
use super::label_window::Content;
use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use std::path::PathBuf;

/// Terminal border.
#[derive(Clone, Debug, PartialEq)]
pub struct Border {
    /// X11 window of the terminal.
    pub window: u32,
    pub color: Rgb,
    pub opacity: f64,
    pub thickness: i32,
    /// Time of the last finished turn, empty while working.
    pub completion: String,
}

/// One change to a terminal's outline. An empty value removes the part.
#[derive(Clone, Debug, PartialEq)]
pub enum Change {
    Border(Border),
    Banner(Option<Banner>),
    Age(Option<Age>),
    Tags(Option<Content>),
    Workflow(Option<PathBuf>),
    Progress(bool),
    Draft(bool),
    Remove,
}

/// A line of input.
#[derive(Clone, Debug, PartialEq)]
pub enum Command {
    Quit,
    Clear,
    Change { note: String, change: Change },
}

/// Read a command line.
///
/// Parameters: line - words separated by spaces.
/// Returns: the command, or nothing when it is unknown or damaged.
pub fn parse(line: &str) -> Option<Command> {
    let words: Vec<&str> = line.split_whitespace().collect();
    let name = words.first()?.to_uppercase();
    let change = match (name.as_str(), words.get(2..)) {
        ("QUIT", _) => return Some(Command::Quit),
        ("CLEAR", _) => return Some(Command::Clear),
        ("REMOVE", _) => Change::Remove,
        (_, None | Some([])) => return None,
        ("PROGRESS", Some(rest)) => Change::Progress(rest[0] == "1"),
        ("DRAFT", Some(rest)) => Change::Draft(rest[0] == "1"),
        ("UPSERT", Some(rest)) => Change::Border(border(rest)?),
        ("LABEL", Some(rest)) => Change::Banner(unless_empty(rest, banner)?),
        ("AGE", Some(rest)) => Change::Age(unless_empty(rest, age)?),
        ("TAGS", Some(rest)) => Change::Tags(unless_empty(rest, tags)?.flatten()),
        ("WORKFLOW", Some(rest)) => Change::Workflow(unless_empty(rest, |rest| {
            Some(PathBuf::from(decode(rest[0])?)).filter(|path| path.is_absolute())
        })?),
        _ => return None,
    };
    Some(Command::Change { note: words.get(1)?.to_string(), change })
}

/// Read a value unless `-` removes it.
///
/// Parameters: words - words after the terminal; read - reader of a value.
/// Returns: the value, an empty one for `-`, or nothing when it is damaged.
fn unless_empty<T>(words: &[&str], read: impl Fn(&[&str]) -> Option<T>) -> Option<Option<T>> {
    if words[0] == "-" { Some(None) } else { read(words).map(Some) }
}

/// Read base64 text.
///
/// Parameters: word - encoded text.
/// Returns: the text, or nothing when it is damaged.
fn decode(word: &str) -> Option<String> {
    String::from_utf8(STANDARD.decode(word).ok()?).ok()
}

/// Read three color parts.
///
/// Parameters: words - words that start with the color.
/// Returns: the color, or nothing when a part is no number.
fn color(words: &[&str]) -> Option<Rgb> {
    let part = |at: usize| Some(words.get(at)?.parse::<i64>().ok()?.clamp(0, 255) as u8);
    Some([part(0)?, part(1)?, part(2)?])
}

/// Read a number that may have a fraction.
///
/// Parameters: word - number.
/// Returns: its whole part, or nothing.
fn whole(word: &str) -> Option<i64> {
    word.parse::<f64>().ok().filter(|value| value.is_finite()).map(|value| value as i64)
}

/// Read a border.
///
/// Parameters: words - window, color, opacity, thickness and optional completion time.
/// Returns: the border, or nothing when it is damaged.
fn border(words: &[&str]) -> Option<Border> {
    let window = words[0];
    let window = window.strip_prefix("0x").map_or_else(|| window.parse(), |digits| u32::from_str_radix(digits, 16));
    Some(Border {
        window: window.ok()?,
        color: color(&words[1..])?,
        opacity: words.get(4)?.parse::<f64>().ok()?.clamp(0.2, 1.0),
        thickness: words.get(5)?.parse::<i32>().ok()?.clamp(1, 24),
        completion: words.get(6).unwrap_or(&"").to_string(),
    })
}

/// Read an account banner.
///
/// Parameters: words - color, reset time, text, and optionally preference and next account.
/// Returns: the banner, or nothing when it is damaged.
fn banner(words: &[&str]) -> Option<Banner> {
    let (preferred, fallback) = match words.get(5..)? {
        [] => (false, ""),
        [flag @ ("0" | "1"), "-"] => (*flag == "1", ""),
        [flag @ ("0" | "1"), next] => {
            next.strip_prefix("CX").filter(|number| number.parse::<u32>().is_ok_and(|n| n.to_string() == **number && n > 0))?;
            (*flag == "1", *next)
        }
        _ => return None,
    };
    let prefix = String::from_utf8_lossy(&STANDARD.decode(words[4]).ok()?).trim().to_string();
    Some(Banner { prefix, deadline: whole(words[3])?, color: color(words)?, preferred, fallback: fallback.into() })
}

/// Read a work clock.
///
/// Parameters: words - color, time, and optionally mode, commits behind, forecast, unpushed commits,
/// Antigravity launch and its start.
/// Returns: the clock, or nothing when it is damaged.
fn age(words: &[&str]) -> Option<Age> {
    let mode = match words.get(4).unwrap_or(&"").to_lowercase().as_str() {
        "run" => Mode::Run,
        "wait" => Mode::Wait,
        "pause" => Mode::Pause,
        _ => Mode::Ago,
    };
    let count = |at: usize| words.get(at).and_then(|word| word.parse().ok()).unwrap_or(0_i64).max(0);
    let (launch, native_start) = match words.get(8..10) {
        Some(rest) => (decode(rest[0])?, rest[1].parse().ok()?),
        None => Default::default(),
    };
    let estimate = words.get(6).filter(|word| **word != "-").map_or_else(|| Some(String::new()), |word| decode(word))?;
    Some(Age { since: whole(words.get(3)?)?, color: color(words)?, mode, behind: count(5), unpushed: count(7), estimate, launch, native_start })
}

/// Read skill tags.
///
/// Parameters: words - color and names.
/// Returns: the label, an empty one without names, or nothing when it is damaged.
fn tags(words: &[&str]) -> Option<Option<Content>> {
    let color = color(words)?;
    let text = String::from_utf8_lossy(&STANDARD.decode(words.get(3)?).ok()?).into_owned();
    let names: Vec<&str> = text.split(" · ").map(str::trim).filter(|name| !name.is_empty()).collect();
    Some((!names.is_empty()).then(|| Content::Plain { text: names.join(" · "), color }))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Read the change of a line for terminal `n`.
    ///
    /// Parameters: line - command.
    /// Returns: the change, or nothing.
    fn change(line: &str) -> Option<Change> {
        match parse(line)? {
            Command::Change { note, change } if note == "n" => Some(change),
            other => panic!("{other:?}"),
        }
    }

    /// Every command is read, with values kept in their ranges.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_commands() {
        assert_eq!(parse("quit"), Some(Command::Quit));
        assert_eq!(parse("CLEAR"), Some(Command::Clear));
        assert_eq!(change("REMOVE n"), Some(Change::Remove));
        assert_eq!(change("PROGRESS n 1"), Some(Change::Progress(true)));
        assert_eq!(change("DRAFT n 0"), Some(Change::Draft(false)));
        let border = Border { window: 26, color: [255, 0, 3], opacity: 0.2, thickness: 24, completion: "t".into() };
        assert_eq!(change("UPSERT n 0x1a 999 -4 3 0.01 90 t"), Some(Change::Border(border)));
        let banner = Banner { prefix: "CX1".into(), deadline: 9, color: [1, 2, 3], preferred: true, fallback: "CX2".into() };
        assert_eq!(change("LABEL n 1 2 3 9.7 Q1gx 1 CX2"), Some(Change::Banner(Some(banner))));
        let Some(Change::Age(Some(clock))) = change("AGE n 1 2 3 40 run 2 fjVt 7 YQ== 5") else { panic!("clock") };
        assert_eq!((clock.since, clock.mode, clock.behind, clock.unpushed, clock.native_start), (40, Mode::Run, 2, 7, 5));
        assert_eq!((clock.estimate.as_str(), clock.launch.as_str()), ("~5m", "a"));
        let tags = Content::Plain { text: "a · b".into(), color: [1, 2, 3] };
        assert_eq!(change("TAGS n 1 2 3 YSDCtyBiIMK3IA=="), Some(Change::Tags(Some(tags))));
        assert_eq!(change("WORKFLOW n L3A="), Some(Change::Workflow(Some("/p".into()))));
        for name in ["LABEL", "AGE", "TAGS", "WORKFLOW"] {
            assert!(change(&format!("{name} n -")).is_some(), "{name}");
        }
    }

    /// Damaged lines change nothing.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn rejects_damaged_lines() {
        for line in [
            "", "NOPE n 1", "UPSERT n x 1 2 3 1 2", "UPSERT n 1 1 2 3 1", "LABEL n 1 2 3 9", "LABEL n 1 2 3 9 Q1gx 1", "LABEL n 1 2 3 9 Q1gx 2 CX2",
            "LABEL n 1 2 3 9 Q1gx 1 CX0", "LABEL n 1 2 3 9 !!", "AGE n 1 2 3", "AGE n 1 2 3 4 run 0 !!", "TAGS n 1 2 3", "WORKFLOW n cA==", "PROGRESS n",
        ] {
            assert_eq!(parse(line), None, "{line}");
        }
    }
}
