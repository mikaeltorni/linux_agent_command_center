//! Reports in the JSON documents of Gemini and Cline.

use super::{first, positive, project_key, timestamp, Usage};
use serde_json::Value;
use std::fs;
use std::path::Path;

/// Times after the year 2999 are damage.
pub const LATEST: f64 = 32_503_680_000.0;

/// Read a JSON document.
///
/// Parameters: path - file.
/// Returns: the document, or null when it cannot be read.
fn document(path: &Path) -> Value {
    fs::read(path).ok().and_then(|bytes| serde_json::from_slice(&bytes).ok()).unwrap_or_default()
}

/// Read the messages of a Gemini chat.
///
/// Parameters: path - chat file; since - start of the longest rate window.
/// Returns: the usage.
pub fn gemini(path: &Path, since: f64) -> Usage {
    let chat = document(path);
    let project = project_key(first(&chat, &["cwd", "projectPath"]).as_str().unwrap_or_default());
    let mut usage = Usage::default();
    for message in chat["messages"].as_array().into_iter().flatten() {
        let tokens = positive(first(first(message, &["tokens", "usageMetadata"]), &["totalTokens", "totalTokenCount"]));
        if let Some(at) = timestamp(first(message, &["timestamp", "time"])).filter(|_| tokens > 0) {
            usage.add(at, tokens, tokens, &project, since);
        }
    }
    usage
}

/// Read the messages of a Cline session.
///
/// Parameters: path - message file; since - start of the longest rate window.
/// Returns: the usage.
pub fn cline(path: &Path, since: f64) -> Usage {
    let mut usage = Usage::default();
    for message in document(path)["messages"].as_array().into_iter().flatten().filter(|message| message["role"] == "assistant") {
        let metrics = &message["metrics"];
        let tokens = positive(&metrics["outputTokens"]);
        let input: i64 = ["inputTokens", "cacheReadTokens", "cacheWriteTokens"].iter().map(|name| positive(&metrics[*name])).sum();
        if let Some(at) = timestamp(&message["ts"]).filter(|at| *at > 0.0 && *at < LATEST && tokens + input > 0) {
            usage.add(at, tokens, tokens + input, "", since);
        }
    }
    usage
}
