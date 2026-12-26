//! Draws outlines and labels on agent terminals, as told on standard input.

use acc_tools::outline::app::App;
use std::process::ExitCode;

/// Run until standard input ends or `QUIT` arrives.
///
/// Parameters: none.
/// Returns: 0, or 1 when the display cannot be used.
fn main() -> ExitCode {
    match App::open().and_then(App::run) {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("acc-outline-helper: {message}");
            ExitCode::FAILURE
        }
    }
}
