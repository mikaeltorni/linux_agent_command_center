//! Entry point of the NVIDIA Responses-to-Chat proxy service.

use acc_tools::nvidia_proxy::{requests_log::RequestsLog, server, settings};
use std::path::PathBuf;
use std::process::ExitCode;

/// Validate the environment and serve.
/// Parameters: none; command-line arguments are ignored.
/// Returns: 2 for refused settings, 1 when the address cannot be used.
fn main() -> ExitCode {
    eprintln!("nvidia-responses-proxy parameters=environment");
    let settings = match settings::load(|name| std::env::var(name).ok()) {
        Ok(settings) => settings,
        Err(error) => {
            eprintln!("nvidia-responses-proxy: refusing to start: {error}");
            return ExitCode::from(2);
        }
    };
    let directory = |name: &str| std::env::var_os(name).filter(|value| !value.is_empty()).map(PathBuf::from);
    let state_home = directory("XDG_STATE_HOME")
        .unwrap_or_else(|| directory("HOME").unwrap_or_default().join(".local/state"));
    match server::serve(settings, RequestsLog::new(&state_home)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("nvidia-responses-proxy: {error}");
            ExitCode::FAILURE
        }
    }
}
