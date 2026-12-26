//! Faint provider logos behind Kitty terminals.
//!
//! `pixbuf` reads and writes pictures, `image` tints and caches them, and this
//! file sends each terminal its logo when the logo or terminal changed.

mod image;
mod pixbuf;

use crate::process::output_within;
use crate::pytext::strip;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashSet};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::thread;
use std::time::Duration;

const KITTY_WAIT: Duration = Duration::from_secs(2);
const MAX_CALLS: usize = 8;
/// The shared default socket; it does not name one terminal.
const SHARED_SOCKET: &str = crate::outline::targets::SHARED_ADDRESS;

/// Logo of one terminal.
#[derive(Clone, Debug, Deserialize)]
pub struct Style {
    kind: String,
    /// Six hexadecimal digits.
    color: String,
}

/// Kitty window that shows a terminal.
#[derive(Clone, Debug, Deserialize)]
pub struct Target {
    note_id: String,
    listen_on: String,
    window_id: String,
}

/// Logos wanted now, and what earlier calls did.
#[derive(Debug, Deserialize)]
pub struct Request {
    styles: BTreeMap<String, Style>,
    targets: Vec<Target>,
    /// Fingerprint of the logo each terminal already shows.
    applied: BTreeMap<String, String>,
    /// Kitty program file that fits the logo to its window.
    kitten: PathBuf,
    cache_dir: Option<PathBuf>,
}

/// Outcome of a call.
#[derive(Debug, Serialize)]
pub struct Outcome {
    applied: BTreeMap<String, String>,
    /// Failed terminals with the reason; the next call tries them again.
    failed: BTreeMap<String, String>,
}

/// Send new or changed logos to their terminals.
///
/// Parameters: request - wanted logos and earlier fingerprints.
/// Returns: the new fingerprints and the failures.
pub fn sync(request: &Request) -> Outcome {
    let opacity = opacity(std::env::var("ACC_KITTY_BACKGROUND_LOGO_OPACITY").ok().as_deref());
    let mut outcome = Outcome { applied: request.applied.clone(), failed: BTreeMap::new() };
    outcome.applied.retain(|note, _| request.styles.contains_key(note));
    let mut changed = Vec::new();
    for (note, style) in &request.styles {
        let mut windows: Vec<&Target> = request.targets.iter().filter(|target| usable(target, note)).collect();
        windows.sort_by_key(|target| (&target.listen_on, &target.window_id));
        if windows.is_empty() {
            outcome.applied.remove(note);
            continue;
        }
        let places: Vec<String> =
            windows.iter().map(|target| format!("{}::{}", target.listen_on, target.window_id)).collect();
        let wanted = format!("{}|{}|{opacity:.4}|{}", image::kind(&style.kind), style.color, places.join("|"));
        if outcome.applied.get(note) != Some(&wanted) {
            changed.push((note, style, windows, wanted));
        }
    }
    for batch in changed.chunks(MAX_CALLS) {
        let results: Vec<_> = thread::scope(|scope| {
            let jobs: Vec<_> = batch
                .iter()
                .map(|(_, style, windows, _)| scope.spawn(move || show(request, style, windows, opacity)))
                .collect();
            jobs.into_iter().map(|job| job.join().unwrap_or_else(|_| Err("logo worker stopped".into()))).collect()
        });
        for ((note, _, _, wanted), result) in batch.iter().zip(results) {
            match result {
                Ok(()) => drop(outcome.applied.insert((*note).clone(), wanted.clone())),
                Err(error) => drop(outcome.failed.insert((*note).clone(), error)),
            }
        }
    }
    outcome
}

/// Tell whether a window belongs to a terminal and can be addressed.
///
/// Parameters: target - Kitty window; note - terminal.
/// Returns: true when Kitty can be called for it.
fn usable(target: &Target, note: &str) -> bool {
    target.note_id == note
        && !target.window_id.is_empty()
        && !target.listen_on.is_empty()
        && target.listen_on != SHARED_SOCKET
}

/// Show a logo in every window of one terminal.
///
/// Parameters: request - shared paths; style - logo; windows - Kitty windows; opacity - strength.
/// Returns: nothing, or the first problem.
fn show(request: &Request, style: &Style, windows: &[&Target], opacity: f64) -> Result<(), String> {
    let cache = request
        .cache_dir
        .clone()
        .unwrap_or_else(|| crate::window_select::index::state_dir().join("kitty-background-logos"));
    let folders = icon_folders(&request.kitten);
    let picture = image::tinted(&style.kind, &style.color, opacity, &folders, &cache)?;
    let mut result = Ok(());
    for target in windows {
        let mut kitty = Command::new("kitty");
        kitty.args(["@", "--to", &target.listen_on, "kitten", "--match"]);
        kitty.arg(format!("id:{}", target.window_id)).arg(&request.kitten).arg(&picture).arg("0.5");
        if let Err(error) = output_within(&mut kitty, KITTY_WAIT) {
            result = result.and(Err(format!("kitty window {}: {error}", target.window_id)));
        }
    }
    result
}

/// List the folders that may hold the provider icons.
///
/// Parameters: kitten - installed or checked out Kitty program.
/// Returns: distinct folders, the checkout first.
fn icon_folders(kitten: &Path) -> Vec<PathBuf> {
    let home = crate::state::home_dir().join(".local/share");
    let data = std::env::var_os("XDG_DATA_HOME").map_or_else(|| home.clone(), PathBuf::from);
    let checkout = kitten.ancestors().nth(2).map(|root| root.join("assets/afk-icons"));
    let shared = [data, home].map(|folder| folder.join("acc-afk-icons"));
    let mut seen = HashSet::new();
    checkout.into_iter().chain(shared).filter(|folder| seen.insert(folder.clone())).collect()
}

/// Read the logo strength chosen by the user.
///
/// Parameters: setting - text of the environment variable.
/// Returns: a number above 0 and up to 1; the default for anything else.
fn opacity(setting: Option<&str>) -> f64 {
    let chosen = setting.and_then(|text| strip(text).parse().ok());
    chosen.filter(|value| *value > 0.0 && *value <= 1.0).unwrap_or(0.16)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Unusable strengths fall back to the default.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn reads_the_strength() {
        assert_eq!(opacity(Some(" 0.4 ")), 0.4);
        for wrong in [None, Some(""), Some("0"), Some("2"), Some("nan"), Some("x")] {
            assert_eq!(opacity(wrong), 0.16, "{wrong:?}");
        }
    }
}
