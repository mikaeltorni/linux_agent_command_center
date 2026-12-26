//! Vibe account operations exposed through the tracker CLI.

use super::Tracker;

/// Open the dedicated Mistral login and refresh usage.
/// Parameters: tracker - state directory for the usage cache.
/// Returns: zero after confirmed login and refresh, otherwise 1.
pub(crate) fn login(tracker: &Tracker) -> u8 {
    eprintln!("tracker=<redacted>");
    let status = if crate::vibe_admin::login(&tracker.root) { 0 } else { 1 };
    eprintln!("result={status}");
    status
}
