//! Claude requests in the pxpipe log, which also has calls that the transcripts lack.

use super::logs::record;
use super::{positive, timestamp, Days};
use crate::{clock, tracker};
use serde::Deserialize;
use serde_json::{json, Value};
use std::fs::File;
use std::io::{self, BufRead, BufReader, Seek, SeekFrom};
use std::path::Path;

/// A line of the pxpipe log.
#[derive(Deserialize)]
struct Call {
    #[serde(default)]
    path: Value,
    #[serde(default)]
    status: Value,
    #[serde(default)]
    model: Value,
    #[serde(default)]
    ts: Value,
    #[serde(default)]
    input_tokens: Value,
    #[serde(default)]
    output_tokens: Value,
    #[serde(default)]
    cache_create_tokens: Value,
    #[serde(default)]
    cache_read_tokens: Value,
}

/// Read a successful Claude request.
///
/// Parameters: line - log line.
/// Returns: its time and processed tokens, or None for other lines.
fn call(line: &[u8]) -> Option<(f64, i64)> {
    let call: Call = record(line, &["/v1/messages"])?;
    let claude = call.model.as_str().is_some_and(|model| model.starts_with("claude"));
    if call.path != "/v1/messages" || call.status.as_f64() != Some(200.0) || !claude {
        return None;
    }
    let tokens = [&call.input_tokens, &call.output_tokens, &call.cache_create_tokens, &call.cache_read_tokens].into_iter().map(positive).sum();
    let at = timestamp(&call.ts)?;
    (tokens > 0).then_some((at, tokens))
}

/// Where the last read ended, and the totals so far.
#[derive(Clone, Default, PartialEq)]
struct Progress {
    /// First line, which tells a new log from the old one.
    head: String,
    offset: u64,
    last: f64,
    days: Days,
}

/// Add the new requests to the retained totals.
///
/// Parameters: log - pxpipe log; saved - file with the totals.
/// Returns: processed tokens by day.
pub fn daily(log: &Path, saved: &Path) -> Days {
    let state = tracker::read_or_empty(saved);
    let field = |name: &str| state.get(name).cloned().unwrap_or_default();
    let before = Progress {
        head: field("head").as_str().unwrap_or_default().to_string(),
        offset: field("offset").as_u64().unwrap_or(0),
        last: field("last").as_f64().unwrap_or(0.0),
        days: super::retained::days(&field("days")),
    };
    let mut now = before.clone();
    match read(log, &mut now) {
        Err(error) if error.kind() != io::ErrorKind::NotFound => eprintln!("cannot read {}: {error}", log.display()),
        _ => {}
    }
    if now != before {
        super::retained::save(saved, &json!({"head": now.head, "offset": now.offset, "last": now.last, "days": now.days}));
    }
    now.days
}

/// Read the complete lines after the last position.
///
/// Parameters: log - pxpipe log; progress - position and totals to extend.
/// Returns: nothing, or the read error.
fn read(log: &Path, progress: &mut Progress) -> io::Result<()> {
    let mut source = BufReader::new(File::open(log)?);
    let mut line = Vec::new();
    source.read_until(b'\n', &mut line)?;
    let head = String::from_utf8_lossy(&line).into_owned();
    let mut cutoff = 0.0;
    if head != progress.head || source.get_ref().metadata()?.len() < progress.offset {
        // A new log may repeat requests that were counted before.
        (progress.offset, cutoff) = (0, progress.last);
    }
    source.seek(SeekFrom::Start(progress.offset))?;
    loop {
        line.clear();
        source.read_until(b'\n', &mut line)?;
        if !line.ends_with(b"\n") {
            break;
        }
        progress.offset += line.len() as u64;
        if let Some((at, tokens)) = call(&line).filter(|(at, _)| *at > cutoff) {
            *progress.days.entry(clock::local_date(at)).or_default() += tokens;
            progress.last = progress.last.max(at);
        }
    }
    progress.head = if head.ends_with('\n') { head } else { String::new() };
    Ok(())
}
