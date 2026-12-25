//! Reads transcript records, whole or only from the end of a file.

use super::extract::parse;
use serde_json::Value;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom};
use std::path::Path;

// Tail window after the first full scan. Active worktrees repeat across tool
// records, so a bounded refresh stays cheap for transcripts of many megabytes.
const TAIL_BYTES: u64 = 262_144;

/// Open a transcript at the start of a line.
///
/// Parameters: path - transcript; tail_only - start in the last window instead of at the beginning.
/// Returns: a reader, ended after the window for a tail.
fn open(path: &Path, tail_only: bool) -> io::Result<Box<dyn BufRead>> {
    let mut file = File::open(path)?;
    if !tail_only {
        return Ok(Box::new(BufReader::with_capacity(1 << 16, file)));
    }
    let size = file.metadata()?.len();
    let cut = size > TAIL_BYTES;
    if cut {
        file.seek(SeekFrom::Start(size - TAIL_BYTES))?;
    }
    let mut reader = BufReader::with_capacity(1 << 16, file).take(TAIL_BYTES);
    if cut {
        // The window starts inside a line.
        reader.skip_until(b'\n')?;
    }
    Ok(Box::new(reader))
}

/// Pass each line of a transcript to a function.
///
/// Parameters: path - transcript; tail_only - read only the last window; visit - receives each line.
/// Returns: an error when the file cannot be read.
pub fn each_line(path: &Path, tail_only: bool, mut visit: impl FnMut(&[u8])) -> io::Result<()> {
    let (mut reader, mut line) = (open(path, tail_only)?, Vec::new());
    while reader.read_until(b'\n', &mut line)? > 0 {
        visit(&line);
        line.clear();
    }
    Ok(())
}

/// Read the records of one Vibe file.
///
/// A journal has one record per line. A chunk file is one JSON array, possibly
/// over several lines, so the text is first read as a whole.
///
/// Parameters: path - journal or chunk file; tail_only - read only the last window.
/// Returns: its JSON objects.
pub fn vibe(path: &Path, tail_only: bool) -> io::Result<Vec<Value>> {
    let mut bytes = Vec::new();
    open(path, tail_only)?.read_to_end(&mut bytes)?;
    let mut records = match parse(&bytes) {
        Some(Value::Array(items)) => items,
        Some(whole @ Value::Object(_)) => vec![whole],
        _ => bytes.split(|byte| *byte == b'\n').filter_map(parse).collect(),
    };
    records.retain(Value::is_object);
    Ok(records)
}
