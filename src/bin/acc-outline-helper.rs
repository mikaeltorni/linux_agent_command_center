//! Draws outlines and labels on agent terminals, as told on standard input.
use acc_tools::outline::{app::App, frame, summaries::Summaries};
use serde_json::json;
use std::path::Path;
use std::process::ExitCode;

/// Run until standard input ends or `QUIT` arrives.
///
/// `--panel PLAN` prints the workflow panel of a plan as JSON and needs no display.
///
/// Parameters: none; reads the command line.
/// Returns: 0, 1 when the display cannot be used, or 2 for a wrong command line.
fn main() -> ExitCode {
    let words: Vec<String> = std::env::args().skip(1).collect();
    match words.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        [] => {}
        ["--panel", plan] => {
            let panel = frame::plan_panel(Path::new(plan), &Summaries::start());
            println!("{}", json!({ "title": panel.text(false), "text": panel.text(true) }));
            return ExitCode::SUCCESS;
        }
        _ => {
            eprintln!("usage: acc-outline-helper [--panel PLAN]");
            return ExitCode::from(2);
        }
    }
    match App::open().and_then(|app| app.run()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("acc-outline-helper: {message}");
            ExitCode::FAILURE
        }
    }
}
