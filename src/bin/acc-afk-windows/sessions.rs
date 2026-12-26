//! Associate a tmux client with the X11 window it was launched from.
use acc_tools::process::output_within;
use std::collections::HashMap;
use std::process::Command;
use std::time::Duration;

const MAX_READERS: usize = 6;

/// Locate a client's WINDOWID without retaining its environment.
/// Parameters: pid - local tmux client process.
/// Returns: X11 identifier when the client is still readable.
fn window_id(pid: u32) -> Option<String> {
    eprintln!("pid={pid}");
    let result = std::fs::read(format!("/proc/{pid}/environ"))
        .ok()
        .and_then(|bytes| {
            bytes.split(|byte| *byte == 0).find_map(|field| {
                field
                    .strip_prefix(b"WINDOWID=")
                    .map(|value| String::from_utf8_lossy(value).into_owned())
            })
        });
    eprintln!("result={result:?}");
    result
}

/// Discover tmux session identities for the login layout.
/// Parameters: none.
/// Returns: window IDs mapped to session names, empty when tmux is offline.
pub fn by_window() -> HashMap<String, String> {
    eprintln!("parameters=none");
    let output = output_within(
        Command::new("tmux").args(["list-clients", "-F", "#{client_session}\t#{client_pid}"]),
        Duration::from_secs(1),
    )
    .unwrap_or_default();
    let text = String::from_utf8_lossy(&output);
    let clients: Vec<_> = text
        .lines()
        .filter_map(|line| {
            let (name, pid) = line.rsplit_once('\t')?;
            Some((name, pid.parse::<u32>().ok()?))
        })
        .collect();
    // Read independent procfs entries concurrently but collect in tmux order
    // so the last client remains authoritative for a repeated window ID.
    let mut result = HashMap::new();
    if !clients.is_empty() {
        std::thread::scope(|scope| {
            let jobs: Vec<_> = clients
                .chunks(clients.len().div_ceil(MAX_READERS))
                .map(|chunk| {
                    scope.spawn(move || {
                        chunk
                            .iter()
                            .filter_map(|&(name, pid)| {
                                window_id(pid).map(|id| (id, name.to_owned()))
                            })
                            .collect::<Vec<_>>()
                    })
                })
                .collect();
            for job in jobs {
                result.extend(job.join().expect("tmux client reader"));
            }
        });
    }
    eprintln!("result={} sessions", result.len());
    result
}
