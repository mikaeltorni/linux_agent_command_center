//! Terminal program that signs one extra Codex account in: `acc-codex-login 2`.

use acc_tools::codex_accounts::{login, root};

/// Run the login terminal of one account.
/// Parameters: none; reads the account number from the command line.
/// Returns: None; exits 2 for a wrong command.
fn main() {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let id = match arguments.as_slice() {
        [id] => id.parse().ok(),
        _ => None,
    };
    let Some(id) = id else {
        eprintln!("usage: acc-codex-login INSTANCE_ID (a whole number)");
        std::process::exit(2);
    };
    let status = login::console(&root(), id).unwrap_or_else(|error| {
        eprintln!("acc-codex-login: {error}");
        1
    });
    std::process::exit(status);
}
