//! Where a project's terminals belong: workspace, monitor and half-screen tile.
//!
//! The notes documents of Phrase Automation and the shared project registry hold the settings.
//! `resolve` reads them; `desktop` moves windows.

pub mod desktop;
pub mod primary;
pub(crate) mod registry;
pub mod resolve;

use serde::Serialize;
use serde_json::Value;

const TILES: [(&str, &str); 4] =
    [("right", "TileRightHalf"), ("left", "TileLeftHalf"), ("top", "TileTopHalf"), ("bottom", "TileBottomHalf")];

/// Desktop placement one project asks for.
#[derive(Clone, Debug, Default, PartialEq, Serialize)]
pub struct Placement {
    pub workspace: Option<i64>,
    pub monitor: Option<i64>,
    pub tile: Option<String>,
}

/// Accept a workspace number.
///
/// Parameters: value - number from a document or the command line.
/// Returns: the number when it is 1 to 10.
pub fn workspace(value: i64) -> Option<i64> {
    (1..=10).contains(&value).then_some(value)
}

/// Accept a monitor number.
///
/// Parameters: value - number from a document or the command line.
/// Returns: the number when it is 1 to 6.
pub fn monitor(value: i64) -> Option<i64> {
    (1..=6).contains(&value).then_some(value)
}

/// Accept a tile name.
///
/// Parameters: value - name in any case, possibly padded.
/// Returns: the lower-case name when it is a supported half.
pub fn tile(value: &str) -> Option<String> {
    let name = crate::pytext::strip(value).to_lowercase();
    TILES.iter().any(|(tile, _)| *tile == name).then_some(name)
}

/// Read a whole number, which excludes `true` and `2.0`.
///
/// Parameters: value - JSON value or nothing.
/// Returns: the number.
fn integer(value: Option<&Value>) -> Option<i64> {
    value.and_then(Value::as_i64)
}
