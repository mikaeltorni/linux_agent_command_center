//! Poll rollout files in discovery order without carrying tracker state across the ABI.
mod hooks;
mod turn;
use super::{alive, queue, Object};
use serde::Deserialize;
use serde_json::{json, Value};
use std::fs::File;
use std::io::{self, BufRead, BufReader, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::thread;

const READERS: usize = 4;
const BATCH_BYTES: usize = 256 * 1024;

#[derive(Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Complete(hooks::Completion),
    Input(hooks::Input),
    Outcome(hooks::Outcome),
    Select(turn::Selection),
    Change(turn::Change),
    Finish {
        job: String,
        jobs: Vec<(String, String)>,
    },
    Interrupts {
        pending: Object,
    },
    Inspect {
        files: Vec<(PathBuf, Option<u64>)>,
    },
    Read {
        path: PathBuf,
        offset: u64,
    },
    Agents {
        pids: Vec<i64>,
    },
    Queue {
        jobs: Vec<(String, i64)>,
    },
}

/// Locate changed files and rewind truncated rollouts.
/// Parameters: files - paths paired with prior byte offsets or None for initialization.
/// Returns: discovery indices, start offsets and observed file sizes.
fn inspect(files: &[(PathBuf, Option<u64>)]) -> Vec<(usize, u64, u64)> {
    eprintln!("files=<rollouts>");
    let width = files.len().div_ceil(READERS).max(1);
    let result = thread::scope(|scope| {
        let workers: Vec<_> = files
            .chunks(width)
            .enumerate()
            .map(|(group, chunk)| {
                scope.spawn(move || {
                    chunk
                        .iter()
                        .enumerate()
                        .filter_map(|(i, (path, offset))| {
                            let size = path.metadata().ok()?.len();
                            let start = offset.filter(|old| *old <= size).unwrap_or_default();
                            (offset.is_none() || start != size).then_some((
                                group * width + i,
                                start,
                                size,
                            ))
                        })
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        workers
            .into_iter()
            .flat_map(|job| job.join().expect("rollout metadata worker"))
            .collect()
    });
    eprintln!("result=<rollout offsets>");
    result
}

/// Bound a read at a whole record and track the original byte count across newline conversion.
/// Parameters: path - rollout; offset - first unread byte.
/// Returns: next offset, normalized lines and whether the caller should read another batch.
fn read(path: &Path, offset: u64) -> io::Result<Value> {
    eprintln!("path=<rollout> offset={offset}");
    let mut file = File::open(path)?;
    file.seek(SeekFrom::Start(offset))?;
    let mut reader = BufReader::new(file);
    let mut batch = String::new();
    while batch.len() < BATCH_BYTES && reader.read_line(&mut batch)? != 0 {}
    let next = offset + batch.len() as u64;
    let normalized = batch.replace("\r\n", "\n").replace('\r', "\n");
    let lines = normalized.split_inclusive('\n').collect::<Vec<_>>();
    let result = json!([next, lines, batch.len() >= BATCH_BYTES]);
    eprintln!("result=<rollout batch>");
    Ok(result)
}

/// Compute file or cleanup changes without copying credentials, prompts or session objects.
/// Parameters: operation - typed poll or process snapshot.
/// Returns: native API reply including only affected indices for cleanup.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation=<watch request>");
    let result = match operation {
        Operation::Complete(query) => query.resolve(),
        Operation::Input(query) => query.resolve(),
        Operation::Outcome(query) => query.resolve(),
        Operation::Select(query) => query.select(),
        Operation::Change(query) => query.plan(),
        Operation::Finish { job, jobs } => turn::finish(job, jobs),
        Operation::Interrupts { mut pending } => json!(queue::clear_interrupts(&mut pending)),
        Operation::Inspect { files } => json!(inspect(&files)),
        Operation::Read { path, offset } => match read(&path, offset) {
            Ok(batch) => batch,
            Err(error) => {
                eprintln!("result={error}");
                return json!({"error":error.to_string()});
            }
        },
        Operation::Agents { pids } => json!(pids
            .into_iter()
            .enumerate()
            .filter_map(|(i, pid)| { (!alive(pid.try_into().unwrap_or_default())).then_some(i) })
            .collect::<Vec<_>>()),
        Operation::Queue { jobs } => json!(jobs
            .into_iter()
            .enumerate()
            .filter_map(|(i, (status, owner))| {
                queue::orphan_patch(&status, owner.try_into().unwrap_or_default())
                    .map(|patch| (i, patch))
            })
            .collect::<Vec<_>>()),
    };
    eprintln!("result=<watch response>");
    json!({"result":result,"events":[]})
}
