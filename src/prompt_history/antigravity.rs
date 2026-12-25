//! Reads the turns of an Antigravity session from its transcripts.

use super::cleaning::compile;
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

/// Read the turns of a session.
///
/// Parameters: files - transcripts in order; events - receives log messages.
/// Returns: the turns in order.
pub fn turns(files: &[PathBuf], events: &mut Vec<Value>) -> Vec<Turn> {
    let mut turns = Vec::new();
    each_record(files, events, |_| true, |record| turns.extend(turn(&record)));
    turns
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
