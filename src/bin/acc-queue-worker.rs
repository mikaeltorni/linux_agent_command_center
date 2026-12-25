//! Background program that keeps the agent table and the Local queue current.

use acc_tools::tracker::{now, queue, Tracker};
use std::time::Duration;

const PERIOD: Duration = Duration::from_secs(2);

/// Settle the queue every two seconds until the program is stopped.
/// Parameters: none; reads the environment.
/// Returns: never.
fn main() {
    let tracker = Tracker::from_env();
    println!("Agent Command Center Local queue worker. Detach tmux with Ctrl-b, then d.");
    let mut shown = String::new();
    loop {
        let mut counts = String::new();
        let result = tracker.update(|state| {
            let changed = queue::settle(&tracker, state);
            counts = queue::counts(state);
            changed
        });
        if let Err(error) = result {
            tracker.log.add(&format!("queue worker error: {error}"));
            counts = format!("error: {error}");
        }
        if counts != shown {
            println!("{} {counts}", now());
            shown = counts;
        }
        std::thread::sleep(PERIOD);
    }
}
