//! Global Git commit-msg hook that removes AI attribution.

use std::process::ExitCode;

/// Clean the commit message file that Git names.
/// Parameters: none; the first command-line argument is the message file.
/// Returns: 0 on success, 1 for a file error, 2 without an argument.
fn main() -> ExitCode {
    let Some(path) = std::env::args_os().nth(1) else {
        eprintln!("usage: acc-commit-msg <commit-msg-file>");
        return ExitCode::from(2);
    };
    let cleaned = std::fs::read(&path).and_then(|message| {
        let clean = acc_tools::commit_message::sanitize(&message);
        if clean == message { Ok(()) } else { std::fs::write(&path, clean) }
    });
    match cleaned {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("acc-commit-msg: {}: {error}", path.to_string_lossy());
            ExitCode::FAILURE
        }
    }
}
