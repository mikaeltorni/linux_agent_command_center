//! Implementation hashes embedded by the standalone Unicode data generator.

use sha2::{Digest, Sha256};

/// Hash every native generator module, including this provenance owner.
/// Parameters: none.
/// Returns: lowercase SHA-256 covering orchestration, records, broker, and this owner.
pub(crate) fn generator() -> String {
    let digest = Sha256::new()
        .chain_update(include_bytes!("unicode_generate.rs"))
        .chain_update(include_bytes!("unicode_generate_records.rs"))
        .chain_update(include_bytes!("unicode_generate_oracle.rs"))
        .chain_update(include_bytes!("unicode_generate_provenance.rs"))
        .finalize();
    format!("{digest:x}")
}

/// Hash the standalone binary entrypoint.
/// Parameters: none.
/// Returns: lowercase SHA-256 of the entrypoint source.
pub(crate) fn entrypoint() -> String {
    format!(
        "{:x}",
        Sha256::digest(include_bytes!("../bin/acc-generate-afk-unicode-names.rs"))
    )
}
