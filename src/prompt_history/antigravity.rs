//! Reads the turns of an Antigravity session from its transcripts.

use super::attachments;
use super::cleaning::{self, compile};
use super::content::{plain, text};
use super::{Turn, each_record};
use crate::pytext::strip;
use regex::Regex;
use serde_json::Value;
use std::path::PathBuf;
use std::sync::LazyLock;

/// What the user wrote, inside the recorded model input.
static REQUEST: LazyLock<Regex> = LazyLock::new(|| compile(r"(?s)<USER_REQUEST>(.*?)</USER_REQUEST>"));
/// Number of attached pictures.
static UPLOADS: LazyLock<Regex> =
    LazyLock::new(|| compile(r"(?i)The user has uploaded\s+(\d{1,4})\s+image\(s\):"));
/// Leading slash command that Antigravity strips from `<USER_REQUEST>` (for example `/goal `).
static LAUNCH_COMMAND: LazyLock<Regex> = LazyLock::new(|| compile(r"\A(/[A-Za-z0-9_-]+\s+)"));

/// Read the turns of a session.
///
/// Parameters: files - transcripts in order; launch - prompt that ACC launched with; events - receives log messages.
/// Returns: the turns in order.
pub fn turns(files: &[PathBuf], launch: &str, events: &mut Vec<Value>) -> Vec<Turn> {
    let mut turns = Vec::new();
    each_record(files, events, |_| true, |record| turns.extend(turn(&record)));
    restore_launch_command(&mut turns, launch);
    turns
}

/// Restore a leading slash command that Antigravity stripped from the first recorded user turn.
///
/// Parameters: turns - parsed transcript turns in order; launch - prompt that ACC launched with.
/// Returns: None.
fn restore_launch_command(turns: &mut [Turn], launch: &str) {
    let Some(first) = turns.iter_mut().find(|turn| turn.is_user()) else { return };
    let launch_id = attachments::identity(&cleaning::clean(launch, "antigravity", 0));
    let Some(prefix) = LAUNCH_COMMAND.captures(&launch_id).and_then(|found| found.get(1)) else { return };
    let remainder = strip(&launch_id[prefix.end()..]);
    if remainder.is_empty() {
        return;
    }
    let first_id = attachments::identity(&cleaning::clean(&first.text, "antigravity", 0));
    if first_id == remainder {
        first.text = format!("{}{}", prefix.as_str(), first.text);
    }
}

/// Read one record.
///
/// Parameters: record - transcript record.
/// Returns: the turn, or None for other records.
fn turn(record: &Value) -> Option<Turn> {
    match record["type"].as_str()? {
        "USER_INPUT" if record["source"] == "USER_EXPLICIT" => prompt(record),
        "PLANNER_RESPONSE" => Turn::agent(text(&record["content"])),
        _ => None,
    }
}

/// Read one prompt.
///
/// Parameters: record - record of the user's input.
/// Returns: the turn, or None without text and pictures.
fn prompt(record: &Value) -> Option<Turn> {
    let content = plain(&record["content"]);
    let request = REQUEST.captures(&content).map(|found| strip(&found[1]).to_owned()).unwrap_or_default();
    let media = record["media"].as_array().into_iter().flatten();
    let mut images: Vec<_> = media
        .filter(|item| plain(&item["mime_type"]).starts_with("image/"))
        .map(|item| plain(&item["uri"]))
        .collect();
    let count = UPLOADS.captures(&content).and_then(|found| found[1].parse().ok()).unwrap_or(0);
    images.resize(images.len().max(count), String::new());
    Turn::user(request, images)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A stripped launch slash command is restored only when the remaining text matches.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn restores_stripped_launch_slash_command() {
        let mut matched = vec![Turn::user("Fix it".into(), vec!["/a.png".into()]).unwrap()];
        restore_launch_command(&mut matched, "/goal Fix it");
        assert_eq!(matched[0].text, "/goal Fix it");
        assert_eq!(matched[0].images, ["/a.png"]);

        let mut already = vec![Turn::user("/goal Fix it".into(), vec![]).unwrap()];
        restore_launch_command(&mut already, "/goal Fix it");
        assert_eq!(already[0].text, "/goal Fix it");

        let mut different = vec![Turn::user("Other task".into(), vec![]).unwrap()];
        restore_launch_command(&mut different, "/goal First task");
        assert_eq!(different[0].text, "Other task");
    }
}
