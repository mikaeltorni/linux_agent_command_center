//! Generates versioned Unicode name tables through the matching-Python facade.

use acc_tools::afk::unicode_generate::generate_from_env;
use std::process::ExitCode;

/// Run the standalone generator with options supplied by the public facade.
/// Parameters: none; reads the internal parsed-options environment.
/// Returns: 0 on success and 1 when validation, oracle, or output fails.
fn main() -> ExitCode {
    eprintln!("parameters=none");
    match generate_from_env() {
        Ok(()) => {
            eprintln!("result=<exit=0>");
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("acc-generate-afk-unicode-names: {error}");
            ExitCode::FAILURE
        }
    }
}
