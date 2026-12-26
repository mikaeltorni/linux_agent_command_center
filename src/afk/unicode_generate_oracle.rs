//! Matching-interpreter oracle process for standalone Unicode data generation.

use serde::de::DeserializeOwned;
use serde::Deserialize;
use serde_json::{json, Value};
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

const BATCH_SIZE: usize = 4096;

/// Literal-evaluation operations used by the record owner.
pub(crate) trait LiteralOracle {
    /// Evaluate names in bounded batches.
    /// Parameters: names - Unicode names without braces.
    /// Returns: decoded strings or None in the input order.
    fn literal_values(&mut self, names: &[String]) -> io::Result<Vec<Option<String>>>;
}

#[derive(Deserialize)]
pub(crate) struct VersionReply {
    pub unicode: String,
    pub python: String,
}

#[derive(Deserialize)]
pub(crate) struct RowsReply {
    pub rows: Vec<(u32, String)>,
}

#[derive(Deserialize)]
struct ValuesReply {
    values: Vec<Option<String>>,
}

/// A Python facade subprocess speaking newline-delimited JSON on stdin/stdout.
pub(crate) struct Oracle {
    child: Child,
    input: Option<BufWriter<ChildStdin>>,
    output: Option<BufReader<ChildStdout>>,
}

impl Oracle {
    /// Start the matching Python interpreter in internal broker mode.
    /// Parameters: python - interpreter executable; script - facade path.
    /// Returns: the connected oracle process.
    pub fn new(python: &str, script: &str) -> io::Result<Self> {
        eprintln!("oracle=<python={python} script={script}>");
        let mut child = Command::new(python)
            .arg(script)
            .arg("--oracle-broker")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()?;
        let input = child.stdin.take().ok_or_else(|| {
            io::Error::new(io::ErrorKind::BrokenPipe, "oracle stdin is unavailable")
        })?;
        let output = child.stdout.take().ok_or_else(|| {
            io::Error::new(io::ErrorKind::BrokenPipe, "oracle stdout is unavailable")
        })?;
        Ok(Self {
            child,
            input: Some(BufWriter::new(input)),
            output: Some(BufReader::new(output)),
        })
    }

    /// Send one request and decode its typed response.
    /// Parameters: request - JSON operation and operands.
    /// Returns: the decoded success response or the broker's error.
    fn request<T: DeserializeOwned>(&mut self, request: Value) -> io::Result<T> {
        let operation = request
            .get("op")
            .and_then(Value::as_str)
            .unwrap_or("unknown");
        eprintln!("request=<op={operation}>");
        {
            let input = self.input.as_mut().ok_or_else(|| {
                io::Error::new(io::ErrorKind::BrokenPipe, "oracle input is closed")
            })?;
            serde_json::to_writer(&mut *input, &request)
                .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
            input.write_all(b"\n")?;
            input.flush()?;
        }
        let mut line = String::new();
        let output = self
            .output
            .as_mut()
            .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "oracle output is closed"))?;
        if output.read_line(&mut line)? == 0 {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "oracle closed without a response",
            ));
        }
        let value: Value = serde_json::from_str(&line)
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
        if let Some(message) = value.get("error").and_then(Value::as_str) {
            return Err(io::Error::new(io::ErrorKind::InvalidData, message));
        }
        let result = serde_json::from_value(value)
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
        eprintln!("result=<op={operation} reply-bytes={}>", line.len());
        Ok(result)
    }

    /// Read the interpreter and Unicode versions.
    /// Parameters: none.
    /// Returns: matching-interpreter identity.
    pub fn version(&mut self) -> io::Result<VersionReply> {
        self.request(json!({"op": "version"}))
    }

    /// Read and independently verify canonical rows with Python.
    /// Parameters: path - canonical TSV; version - expected Unicode version.
    /// Returns: sorted code-point/name rows.
    pub fn canonical(&mut self, path: &str, version: &str) -> io::Result<Vec<(u32, String)>> {
        Ok(self
            .request::<RowsReply>(json!({
                "op": "canonical", "path": path, "version": version,
            }))?
            .rows)
    }

    /// Evaluate one literal batch.
    /// Parameters: names - batch of Unicode names.
    /// Returns: decoded optional strings.
    fn literals_batch(&mut self, names: &[String]) -> io::Result<Vec<Option<String>>> {
        Ok(self
            .request::<ValuesReply>(json!({"op": "literals", "names": names}))?
            .values)
    }

    /// Close the protocol and reap the interpreter.
    /// Parameters: none.
    /// Returns: None, or an error for a failing broker exit.
    pub fn close(mut self) -> io::Result<()> {
        self.input.take();
        self.output.take();
        let status = self.child.wait()?;
        if status.success() {
            eprintln!("result=<oracle exit=0>");
            Ok(())
        } else {
            Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("oracle exited with {status}"),
            ))
        }
    }
}

impl LiteralOracle for Oracle {
    /// Evaluate all names in bounded, ordered batches.
    /// Parameters: names - Unicode names without braces.
    /// Returns: decoded strings or None in the input order.
    fn literal_values(&mut self, names: &[String]) -> io::Result<Vec<Option<String>>> {
        eprintln!("names=<batch count={}>", names.len());
        let mut result = Vec::with_capacity(names.len());
        for chunk in names.chunks(BATCH_SIZE) {
            let values = self.literals_batch(chunk)?;
            if values.len() != chunk.len() {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "oracle literal batch length differs",
                ));
            }
            result.extend(values);
        }
        let accepted = result.iter().filter(|value| value.is_some()).count();
        eprintln!("result=<batch={} accepted={accepted}>", result.len());
        Ok(result)
    }
}

impl Drop for Oracle {
    /// Close pipes and reap or terminate an abandoned broker.
    /// Parameters: none.
    /// Returns: None.
    fn drop(&mut self) {
        self.input.take();
        self.output.take();
        if matches!(self.child.try_wait(), Ok(None)) {
            let _ = self.child.kill();
        }
        let _ = self.child.wait();
    }
}
