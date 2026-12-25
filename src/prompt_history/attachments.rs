//! Finds pictures that a prompt names in its text and shows them as numbered markers.

use super::cleaning::compile;
use crate::pytext::{is_space, split_lines, strip};
use regex::Regex;
use std::collections::HashSet;
use std::ops::Range;
use std::sync::LazyLock;

/// First line of the list of pictures that ACC adds to a launch prompt.
pub const HEADER: &str = "The user-provided image attachments below are part of this task. Before solving it, \
    inspect every path below with your image or file-reading tool:";
/// File name extensions of pictures.
const EXTENSIONS: [&str; 6] = ["png", "jpg", "jpeg", "gif", "webp", "bmp"];

/// Line of the picture list.
static LISTED: LazyLock<Regex> =
    LazyLock::new(|| compile(r#"\A- (?:@(?:'[^'\n]+'|/\S+)|"(?:[^"\\]|\\.)+")\z"#));
/// Markers at the end of a text.
static TRAILING: LazyLock<Regex> =
    LazyLock::new(|| compile(r"((?:🖼\s*\d+(?:,\d+)*)(?:\s+🖼\s*\d+(?:,\d+)*)*)\s*\z"));
/// Any marker, with the space before it.
static MARKER: LazyLock<Regex> = LazyLock::new(|| compile(r"\s*🖼\s*\d+(?:,\d+)*"));
/// Numbers of a marker.
static NUMBERS: LazyLock<Regex> = LazyLock::new(|| compile(r"🖼\s*(\d+(?:\s*,\s*\d+)*)"));
/// Start of a reference to a picture. The path after `file` and `mention` is checked separately.
static REFERENCE: LazyLock<Regex> = LazyLock::new(|| {
    compile(concat!(
        r"(?P<tag><image\b[^>]*>.*?</image\s*>|<image\b[^>]*/?>)",
        r"|(?P<file>(?i:\bimage\s+file:\s*(?:file://)?(?:/|~/)))",
        r"|\[Image\s+#?(?P<number>\d+)\]",
        r"|@'[^']*?\.(?:png|jpe?g|gif|webp|bmp)'",
        r"|(?P<mention>@(?:/|~/))",
    ))
});
/// Path that can follow a numbered placeholder.
static SUFFIX: LazyLock<Regex> = LazyLock::new(|| compile(r"\A:\s*(?:file://)?(?:/|~/)"));
/// Path inside an `<image>` tag.
static TAG_PATH: LazyLock<Regex> = LazyLock::new(|| compile(r#"\bpath="([^"]+)""#));
/// Path inside any other reference.
static PATH: LazyLock<Regex> = LazyLock::new(|| compile(r"(?s)(?:~/|/).*"));

/// A picture named in a text.
struct Reference {
    /// Bytes of the text it covers.
    span: Range<usize>,
    /// Whether it is an `<image>` tag.
    tag: bool,
    /// Number it carries itself.
    number: Option<u64>,
}

/// Find the end of a picture path.
///
/// Parameters: text - text that follows the start of the path; ignore_case - accept upper-case extensions.
/// Returns: the length of the path, or None when it does not name a picture.
fn path_end(text: &str, ignore_case: bool) -> Option<usize> {
    let word = text.split(is_space).next().unwrap_or_default();
    for (dot, _) in word.match_indices('.') {
        let rest = &word.as_bytes()[dot + 1..];
        for extension in EXTENSIONS {
            let Some(found) = rest.get(..extension.len()) else { continue };
            let same = if ignore_case {
                found.eq_ignore_ascii_case(extension.as_bytes())
            } else {
                found == extension.as_bytes()
            };
            // Prose can follow a pasted path without a space.
            if same && rest.get(extension.len()).is_none_or(u8::is_ascii_alphabetic) {
                return Some(dot + 1 + extension.len());
            }
        }
    }
    None
}

/// Find the pictures that a text names.
///
/// Parameters: text - prompt text.
/// Returns: the references in order.
fn references(text: &str) -> Vec<Reference> {
    let (mut found, mut position) = (Vec::new(), 0);
    while let Some(match_) = REFERENCE.captures_at(text, position) {
        let whole = match_.get(0).expect("whole match");
        let mut end = whole.end();
        let file = match_.name("file").is_some();
        if file || match_.name("mention").is_some() {
            let Some(length) = path_end(&text[end..], file) else {
                position = whole.start() + 1;
                continue;
            };
            end += length;
        }
        let number = match_.name("number");
        if let Some(start) = number.and_then(|_| SUFFIX.find(&text[end..])) {
            end += path_end(&text[end + start.end()..], false).map_or(0, |length| start.end() + length);
        }
        found.push(Reference {
            span: whole.start()..end,
            tag: match_.name("tag").is_some(),
            number: number.and_then(|number| number.as_str().parse().ok()),
        });
        position = end;
    }
    found
}

/// Replace references to pictures with numbered markers.
///
/// Parameters: text - goal or prompt; tags - also replace `<image>` tags.
/// Returns: the text, with neighbouring markers joined.
pub fn compact(text: &str, tags: bool) -> String {
    let (mut result, mut end, mut count) = (String::new(), 0, 0);
    for reference in references(text) {
        if reference.tag && !tags {
            continue;
        }
        count += 1;
        let number = reference.number.unwrap_or(count);
        let between = &text[end..reference.span.start];
        if count > 1 && strip(between).is_empty() {
            result += &format!(",{number}");
        } else {
            result += &format!("{between}🖼 {number}");
        }
        end = reference.span.end;
    }
    if count > 0 && text[end..].starts_with(char::is_alphanumeric) {
        result.push(' ');
    }
    result + &text[end..]
}

/// Number a row of pictures.
///
/// Parameters: numbers - numbers to show.
/// Returns: the marker, or empty text without numbers.
fn marker(numbers: impl Iterator<Item = usize>) -> String {
    let numbers: Vec<_> = numbers.map(|number| number.to_string()).collect();
    if numbers.is_empty() { String::new() } else { format!("🖼 {}", numbers.join(",")) }
}

/// Add markers for recorded pictures that the text does not number yet.
///
/// Parameters: text - cleaned prompt; count - number of recorded pictures.
/// Returns: the text with the missing markers at its end.
pub fn number_native(text: String, count: usize) -> String {
    let present: HashSet<usize> = NUMBERS
        .captures_iter(&text)
        .flat_map(|found| found[1].split(',').filter_map(|number| strip(number).parse().ok()).collect::<Vec<_>>())
        .collect();
    let missing = marker((1..=count).filter(|number| !present.contains(number)));
    match (text.trim_end_matches(is_space), missing.as_str()) {
        (_, "") => text,
        ("", _) => missing,
        (shown, _) => format!("{shown} {missing}"),
    }
}

/// Shorten a prompt to one line, keeping the markers at its end.
///
/// Parameters: text - goal or prompt; limit - largest number of characters.
/// Returns: the line.
pub fn preview(text: &str, limit: usize) -> String {
    let compacted = compact(text, true);
    let line = compacted.split(is_space).filter(|word| !word.is_empty()).collect::<Vec<_>>().join(" ");
    let cut = |text: &str, length: usize| text.chars().take(length).collect::<String>();
    if line.chars().count() <= limit {
        return line;
    }
    let Some(found) = TRAILING.captures(&line) else { return cut(&line, limit) };
    let tail = &found[1];
    let prefix = line[..found.get(0).expect("whole match").start()].trim_end_matches(is_space);
    let room = limit.saturating_sub(tail.chars().count() + 1);
    if room == 0 || prefix.is_empty() {
        return cut(tail, limit);
    }
    format!("{} {tail}", cut(prefix, room).trim_end_matches(is_space))
}

/// Remove the markers of a prompt, to compare it with another copy.
///
/// Parameters: text - cleaned prompt.
/// Returns: the text without markers and outer space.
pub fn identity(text: &str) -> String {
    strip(&MARKER.replace_all(text, "")).to_owned()
}

/// Separate the list of pictures that ACC added to a launch prompt.
///
/// Parameters: text - prompt.
/// Returns: the prompt before the list, and the lines of the list.
pub fn split_list(text: &str) -> (&str, Vec<&str>) {
    let found = match text.strip_prefix(HEADER).and_then(|rest| rest.strip_prefix('\n')) {
        Some(list) => Some(("", list)),
        None => text.rsplit_once(&format!("\n\n{HEADER}\n")),
    };
    if let Some((before, list)) = found {
        let lines = split_lines(list);
        if !list.is_empty() && lines.iter().all(|line| LISTED.is_match(line)) {
            return (before.trim_end_matches(is_space), lines);
        }
    }
    (text, Vec::new())
}

/// Number the pictures of a list.
///
/// Parameters: lines - lines of the list.
/// Returns: the marker, or empty text for an empty list.
pub fn list_marker(lines: &[&str]) -> String {
    marker(1..=lines.len())
}

/// Read the paths of the pictures that a prompt names.
///
/// Parameters: text - prompt before cleaning.
/// Returns: the paths in order.
pub fn paths(text: &str) -> Vec<String> {
    let (_, lines) = split_list(text);
    if !lines.is_empty() {
        return lines.into_iter().filter_map(listed_path).collect();
    }
    let path = |reference: Reference| {
        let shown = &text[reference.span];
        if reference.tag {
            return TAG_PATH.captures(shown).map(|found| found[1].to_owned());
        }
        PATH.find(shown).map(|found| found.as_str().trim_end_matches('\'').to_owned())
    };
    references(text).into_iter().filter_map(path).filter(|path| !path.is_empty()).collect()
}

/// Read the path of one line of the picture list.
///
/// Parameters: line - checked line.
/// Returns: the path, or None for a damaged JSON string.
fn listed_path(line: &str) -> Option<String> {
    let entry = line.strip_prefix("- ").unwrap_or(line);
    if entry.starts_with('"') {
        return serde_json::from_str(entry).ok();
    }
    Some(entry.strip_prefix('@').unwrap_or(entry).trim_matches('\'').to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Every way to name a picture becomes a marker, and other paths stay.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn numbers_named_pictures() {
        for (text, expected) in [
            ("see image file: /tmp/a.PNGthen go", "see 🖼 1 then go"),
            ("[Image #2]: /a/b.png [Image 3] end", "🖼 2,3 end"),
            ("@/a.png.txt.gif and @'/b c.jpg'", "🖼 1 and 🖼 2"),
            ("@/a.png.", "@/a.png."),
            ("<image path=\"/x.png\"></image>\nHi", "🖼 1\nHi"),
        ] {
            assert_eq!(compact(text, true), expected);
        }
        assert_eq!(compact("<image a> @~/b.webp", false), "<image a> 🖼 1");
        assert_eq!(paths("<image path=\"/x.png\"> @'/b c.jpg' @~/d.bmp"), ["/x.png", "/b c.jpg", "~/d.bmp"]);
    }

    /// A shortened prompt keeps its last markers.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn shortens_a_prompt() {
        assert_eq!(preview("one two three [Image #1]", 12), "one two 🖼 1");
        assert_eq!(preview("one  two\nthree", 7), "one two");
        assert_eq!(preview("one two [Image #1]", 3), "🖼 1");
    }

    /// Recorded pictures get the numbers that the text lacks.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn numbers_recorded_pictures() {
        assert_eq!(number_native("a 🖼 1".into(), 3), "a 🖼 1 🖼 2,3");
        assert_eq!(number_native(String::new(), 1), "🖼 1");
        assert_eq!(number_native("a ".into(), 0), "a ");
    }

    /// The launch list is removed only when every line is a path.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn separates_the_launch_list() {
        let text = format!("Fix it\n\n{HEADER}\n- @/a.png\n- \"/b \\\"c.png\"");
        assert_eq!(split_list(&text).0, "Fix it");
        assert_eq!(paths(&text), ["/a.png", "/b \"c.png"]);
        let prose = format!("{HEADER}\nnot a path");
        assert_eq!(split_list(&prose), (prose.as_str(), Vec::new()));
    }
}
