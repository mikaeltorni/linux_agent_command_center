//! Numbers the agent terminals of a workspace the way they look on screen.
//!
//! Monitors come one at a time, left-most first and then top-most, because
//! heads mounted at different heights would otherwise mix their rows. Inside a
//! monitor the windows are numbered row by row. The badges and the arrow
//! shortcuts both use this grid.

use std::cmp::Reverse;
use std::collections::{BTreeMap, HashMap};

/// Screen rectangle in root coordinates.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Area {
    pub x: i64,
    pub y: i64,
    pub width: i64,
    pub height: i64,
}

impl From<[i64; 4]> for Area {
    /// Convert `[x, y, width, height]`.
    ///
    /// Parameters: values - the four numbers.
    /// Returns: the rectangle.
    fn from([x, y, width, height]: [i64; 4]) -> Self {
        Self { x, y, width, height }
    }
}

impl Area {
    /// Double the horizontal center, which keeps it a whole number.
    ///
    /// Parameters: self - rectangle.
    /// Returns: twice the center.
    fn center_x(&self) -> i64 {
        2 * self.x + self.width
    }

    /// Double the vertical center, which keeps it a whole number.
    ///
    /// Parameters: self - rectangle.
    /// Returns: twice the center.
    fn center_y(&self) -> i64 {
        2 * self.y + self.height
    }

    /// Measure the columns two rectangles share.
    ///
    /// Parameters: self, other - rectangles.
    /// Returns: shared width, zero or negative when they are apart.
    fn shared_width(&self, other: &Self) -> i64 {
        (self.x + self.width).min(other.x + other.width) - self.x.max(other.x)
    }

    /// Measure the rows two rectangles share.
    ///
    /// Parameters: self, other - rectangles.
    /// Returns: shared height, zero or negative when they are apart.
    fn shared_height(&self, other: &Self) -> i64 {
        (self.y + self.height).min(other.y + other.height) - self.y.max(other.y)
    }

    /// Tell whether two windows stand side by side rather than stacked.
    ///
    /// Stacked terminals often overlap by a few pixels, so half of the shorter
    /// window must be shared.
    ///
    /// Parameters: self, other - windows.
    /// Returns: true when they belong to one row.
    fn same_row(&self, other: &Self) -> bool {
        let shortest = self.height.min(other.height);
        shortest > 0 && 2 * self.shared_height(other) > shortest
    }
}

/// A terminal placed on screen.
#[derive(Clone, Debug)]
pub struct Tile {
    pub key: String,
    /// Virtual desktop; None when unknown, which forms a group of its own.
    pub desktop: Option<i64>,
    pub area: Area,
    /// Rank of its monitor; None when unknown, which sorts last.
    pub monitor: Option<usize>,
    /// Badge it already carries, which orders windows on the same spot.
    pub order: Option<i64>,
}

/// Arrow shortcut.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Direction {
    Left,
    Right,
    Up,
    Down,
}

/// Order windows that share the same spot.
///
/// Parameters: tile - window.
/// Returns: a sort key.
fn tie_break(tile: &Tile) -> (bool, i64, &str) {
    (tile.order.is_none(), tile.order.unwrap_or(0), &tile.key)
}

/// Record which monitor each window covers most.
///
/// Parameters: tiles - windows to update; monitors - monitors in any order.
/// Returns: None. A window outside every monitor gets no rank.
pub fn assign_monitors(tiles: &mut [Tile], monitors: &[Area]) {
    if monitors.is_empty() {
        return;
    }
    let mut layout = monitors.to_vec();
    layout.sort_by_key(|area| (area.x, area.y, area.width, area.height));
    for tile in tiles {
        tile.monitor = layout
            .iter()
            .map(|monitor| tile.area.shared_width(monitor).max(0) * tile.area.shared_height(monitor).max(0))
            .enumerate()
            .filter(|(_, shared)| *shared > 0)
            .max_by_key(|(rank, shared)| (*shared, Reverse(*rank)))
            .map(|(rank, _)| rank);
    }
}

/// Split the windows of one monitor into rows.
///
/// Parameters: tiles - windows of one monitor and workspace.
/// Returns: rows from top to bottom, each from left to right.
fn rows<'a>(mut tiles: Vec<&'a Tile>) -> Vec<Vec<&'a Tile>> {
    tiles.sort_by_key(|tile| (tile.area.y, tile.area.x, tie_break(tile)));
    let mut rows: Vec<Vec<&'a Tile>> = Vec::new();
    for tile in tiles {
        match rows.last_mut() {
            Some(row) if row.iter().all(|member| member.area.same_row(&tile.area)) => row.push(tile),
            _ => rows.push(vec![tile]),
        }
    }
    for row in &mut rows {
        row.sort_by_key(|tile| (tile.area.center_x(), tie_break(tile)));
    }
    rows
}

/// Number the windows of every workspace from 1.
///
/// Parameters: tiles - windows of any workspaces.
/// Returns: number per window key.
pub fn numbers(tiles: &[Tile]) -> HashMap<&str, usize> {
    let mut groups: BTreeMap<_, Vec<&Tile>> = BTreeMap::new();
    for tile in tiles {
        groups.entry((tile.desktop, tile.monitor.is_none(), tile.monitor)).or_default().push(tile);
    }
    let mut result = HashMap::new();
    let mut last = (None, 0);
    for ((desktop, ..), group) in groups {
        let mut number = if last.0 == Some(desktop) { last.1 } else { 0 };
        for tile in rows(group).into_iter().flatten() {
            number += 1;
            result.insert(tile.key.as_str(), number);
        }
        last = (Some(desktop), number);
    }
    result
}

/// Find the window one arrow step away.
///
/// Rows end at a monitor's edge; from there the step reaches the closest
/// window that lies straight ahead on another monitor. It never wraps.
///
/// Parameters: tiles - windows of any workspaces; key - window holding the selection; direction - step.
/// Returns: the window, or None when there is nothing that way.
pub fn neighbor<'a>(tiles: &'a [Tile], key: &str, direction: Direction) -> Option<&'a Tile> {
    let current = tiles.iter().find(|tile| tile.key == key)?;
    let workspace: Vec<&Tile> = tiles.iter().filter(|tile| tile.desktop == current.desktop).collect();
    let rows = rows(workspace.iter().copied().filter(|tile| tile.monitor == current.monitor).collect());
    let (row, column) = rows
        .iter()
        .enumerate()
        .find_map(|(index, row)| row.iter().position(|tile| tile.key == key).map(|column| (index, column)))?;
    let above = |index: usize| {
        rows.get(index)?
            .iter()
            .copied()
            .min_by_key(|tile| ((tile.area.center_x() - current.area.center_x()).abs(), tie_break(tile)))
    };
    let beside = match direction {
        Direction::Left => column.checked_sub(1).map(|column| rows[row][column]),
        Direction::Right => rows[row].get(column + 1).copied(),
        Direction::Up => row.checked_sub(1).and_then(above),
        Direction::Down => above(row + 1),
    };
    beside.or_else(|| across_monitors(&workspace, current, direction))
}

/// Find the closest window straight ahead on another monitor.
///
/// Parameters: workspace - windows of the current workspace; current - selected window; direction - step.
/// Returns: the window, or None when there is nothing that way.
fn across_monitors<'a>(workspace: &[&'a Tile], current: &Tile, direction: Direction) -> Option<&'a Tile> {
    let horizontal = matches!(direction, Direction::Left | Direction::Right);
    let sign = if matches!(direction, Direction::Right | Direction::Down) { 1 } else { -1 };
    let ahead = |tile: &Tile| {
        let (area, from) = (&tile.area, &current.area);
        let (gap, level) = if horizontal {
            (area.center_x() - from.center_x(), area.shared_height(from) > 0)
        } else {
            (area.center_y() - from.center_y(), area.shared_width(from) > 0)
        };
        (level && gap * sign > 0).then_some(gap.abs())
    };
    workspace
        .iter()
        .copied()
        .filter(|tile| tile.monitor != current.monitor)
        .filter_map(|tile| Some((ahead(tile)?, tie_break(tile), tile)))
        .min_by_key(|(gap, tie, _)| (*gap, *tie))
        .map(|(.., tile)| tile)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Build windows on desktop 0 from `(key, x, y, width, height)`.
    ///
    /// Parameters: windows - keys and rectangles; monitors - screen layout.
    /// Returns: the placed windows.
    fn tiles(windows: &[(&str, [i64; 4])], monitors: &[[i64; 4]]) -> Vec<Tile> {
        let mut result: Vec<Tile> = windows
            .iter()
            .map(|(key, area)| Tile {
                key: key.to_string(),
                desktop: Some(0),
                area: (*area).into(),
                monitor: None,
                order: None,
            })
            .collect();
        assign_monitors(&mut result, &monitors.iter().map(|area| (*area).into()).collect::<Vec<_>>());
        result
    }

    /// List window keys in the order of their numbers.
    ///
    /// Parameters: tiles - windows of one workspace.
    /// Returns: the joined keys.
    fn order(tiles: &[Tile]) -> String {
        let numbers = numbers(tiles);
        let mut keys: Vec<&str> = numbers.keys().copied().collect();
        keys.sort_by_key(|key| numbers[key]);
        keys.concat()
    }

    /// Find the key one step away.
    ///
    /// Parameters: tiles - windows; key - start; direction - step.
    /// Returns: the neighbor's key, or "" at the edge.
    fn step<'a>(tiles: &'a [Tile], key: &str, direction: Direction) -> &'a str {
        neighbor(tiles, key, direction).map_or("", |tile| &tile.key)
    }

    /// Six tiles read left to right and top to bottom, and the arrows follow.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn walks_a_two_row_grid() {
        let grid = tiles(
            &[
                ("e", [640, 500, 640, 500]),
                ("a", [0, 0, 640, 510]),
                ("c", [1280, 4, 640, 500]),
                ("f", [1280, 500, 640, 500]),
                ("b", [640, 0, 640, 500]),
                ("d", [0, 500, 640, 500]),
            ],
            &[],
        );
        assert_eq!(order(&grid), "abcdef");
        let steps = [Direction::Left, Direction::Right, Direction::Up, Direction::Down].map(|way| step(&grid, "e", way));
        assert_eq!(steps, ["d", "f", "b", ""]);
        assert_eq!(step(&grid, "a", Direction::Left), "");
        assert_eq!(step(&grid, "missing", Direction::Left), "");
    }

    /// A monitor is numbered completely before the next, whatever their heights.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn finishes_a_monitor_before_the_next() {
        let monitors = [[3840, 0, 2160, 3840], [0, 1000, 3840, 2160]];
        let grid = tiles(
            &[
                ("c", [3840, 0, 2160, 1900]),
                ("a", [0, 1000, 1920, 2160]),
                ("d", [3840, 1900, 2160, 1900]),
                ("b", [1920, 1000, 1920, 2160]),
                ("e", [9000, 9000, 10, 10]),
            ],
            &monitors,
        );
        assert_eq!(order(&grid), "abcde");
        assert_eq!(step(&grid, "b", Direction::Right), "d");
        assert_eq!(step(&grid, "d", Direction::Left), "b");
        assert_eq!(step(&grid, "a", Direction::Up), "");
    }

    /// Every workspace starts at 1, and windows on one spot keep their badge order.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn numbers_each_workspace() {
        let mut grid = tiles(&[("a", [0, 0, 9, 9]), ("b", [0, 0, 9, 9]), ("c", [0, 0, 9, 9])], &[]);
        grid[2].desktop = Some(1);
        assert_eq!(numbers(&grid), HashMap::from([("a", 1), ("b", 2), ("c", 1)]));
        (grid[0].order, grid[1].order) = (Some(2), Some(1));
        assert_eq!(step(&grid, "b", Direction::Right), "a");
    }
}
