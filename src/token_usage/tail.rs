//! Reads a growing line file without reading its earlier lines again.

use serde::de::IgnoredAny;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom};
use std::path::Path;

/// Bytes kept to recognise the text before the read position.
const MARK: usize = 64;

/// Collects the reports of one line file.
pub trait Log {
    /// Read one line.
    ///
    /// Parameters: line - complete line.
    /// Returns: nothing.
    fn line(&mut self, line: &[u8]);
}

/// The read position of a file.
#[derive(Default)]
pub struct Tail {
    offset: u64,
    mark: Vec<u8>,
}

impl Tail {
    /// Pass the new lines of a file to its log.
    ///
    /// Parameters: path - file; fresh - makes an empty log; log - log so far.
    /// Returns: nothing, or the read error.
    pub fn read<L: Log + ?Sized>(&mut self, path: &Path, fresh: impl Fn() -> Box<L>, log: &mut Box<L>) -> io::Result<()> {
        let mut file = File::open(path)?;
        if !self.continues(&mut file)? {
            *self = Self::default();
            *log = fresh();
        }
        file.seek(SeekFrom::Start(self.offset))?;
        let mut reader = BufReader::with_capacity(1 << 18, file);
        let mut line = Vec::new();
        loop {
            line.clear();
            let size = reader.read_until(b'\n', &mut line)?;
            // The last line may still be incomplete; it is read again then.
            if size == 0 || !line.ends_with(b"\n") && serde_json::from_slice::<IgnoredAny>(&line).is_err() {
                return Ok(());
            }
            log.line(&line);
            self.offset += size as u64;
            self.mark.extend_from_slice(&line[size.saturating_sub(MARK)..]);
            self.mark.drain(..self.mark.len().saturating_sub(MARK));
        }
    }

    /// Tell whether the text before the read position is still the same.
    ///
    /// Parameters: file - open file.
    /// Returns: false when the file was replaced or cut, or the read error.
    fn continues(&self, file: &mut File) -> io::Result<bool> {
        if file.metadata()?.len() < self.offset {
            return Ok(false);
        }
        let mut before = vec![0; self.mark.len()];
        file.seek(SeekFrom::Start(self.offset - self.mark.len() as u64))?;
        file.read_exact(&mut before)?;
        Ok(before == self.mark)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    /// A log that keeps its lines.
    struct Lines(Vec<String>);

    impl Log for Lines {
        fn line(&mut self, line: &[u8]) {
            self.0.push(String::from_utf8_lossy(line).trim().to_string());
        }
    }

    /// Lines are read once, half lines later, and a replaced file from its start.
    ///
    /// Parameters: none.
    /// Returns: nothing.
    #[test]
    fn follows_a_file() {
        let path = std::env::temp_dir().join(format!("acc-tail-{}", std::process::id()));
        let fresh = || Box::new(Lines(Vec::new()));
        let (mut tail, mut log) = (Tail::default(), fresh());
        for (text, expected) in [
            ("1\n[2", vec!["1"]),
            ("1\n[2]", vec!["1", "[2]"]),
            ("1\n[2]\n3\n", vec!["1", "[2]", "", "3"]),
            ("7\n[2]\n3\n4\n", vec!["7", "[2]", "3", "4"]),
            ("5\n", vec!["5"]),
        ] {
            fs::write(&path, text).unwrap();
            tail.read(&path, fresh, &mut log).unwrap();
            assert_eq!(log.0, expected, "{text:?}");
        }
        fs::remove_file(path).unwrap();
    }
}
