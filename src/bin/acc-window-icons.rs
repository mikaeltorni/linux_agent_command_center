//! Install ACC provider window icons and their freedesktop entries.

use acc_tools::window_icons;
use std::process::ExitCode;

/// Install all provider assets when given the sole supported argument.
/// Parameters: none; arguments are read from the process.
/// Returns: 0 on complete success, 1 on partial failure, 2 on usage error.
fn main() -> ExitCode {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    eprintln!("acc-window-icons arguments={arguments:?}");
    if arguments != ["--install-all"] {
        eprintln!("usage: acc-window-icons --install-all");
        eprintln!("acc-window-icons result=2");
        return ExitCode::from(2);
    }
    let installed = window_icons::install_all_provider_window_icons(None);
    println!("Installed {installed} Agent Command Center provider window icons");
    let code = if installed == window_icons::provider_count() {
        0
    } else {
        1
    };
    eprintln!("acc-window-icons result={code}");
    ExitCode::from(code)
}
