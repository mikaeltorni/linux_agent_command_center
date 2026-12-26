//! Places borders and labels around a terminal.

/// Position and size.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Area {
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
}

/// Order of the border strips.
pub const EDGES: [&str; 4] = ["top", "bottom", "left", "right"];

/// Place the four border strips.
///
/// Parameters: area - terminal; thickness - strip width; outside - around the area instead of inside.
/// Returns: strips in the order of `EDGES`, or nothing when the terminal is too small.
pub fn strips(area: Area, thickness: i32, outside: bool) -> Option<[Area; 4]> {
    let Area { x, y, width, height } = area;
    let t = thickness.max(1);
    let at = |x, y, width, height| Area { x, y, width, height };
    if width < 1 || height < 1 {
        return None;
    }
    if outside {
        let long = width + 2 * t;
        return Some([
            at(x - t, y - t, long, t),
            at(x - t, y + height, long, t),
            at(x - t, y, t, height),
            at(x + width, y, t, height),
        ]);
    }
    (width > t * 2 && height > t * 2).then(|| {
        let tall = height - 2 * t;
        [
            at(x, y, width, t),
            at(x, y + height - t, width, t),
            at(x, y + t, t, tall),
            at(x + width - t, y + t, t, tall),
        ]
    })
}

/// Tell whether a terminal jumped.
///
/// Parameters: before, now - areas, absent when unknown.
/// Returns: true for a change of 8 pixels or more, or when only one is known.
pub fn jumped(before: Option<Area>, now: Option<Area>) -> bool {
    match (before, now) {
        (Some(a), Some(b)) => {
            [(a.x, b.x), (a.y, b.y), (a.width, b.width), (a.height, b.height)].iter().any(|(a, b)| (a - b).abs() >= 8)
        }
        (before, now) => before != now,
    }
}

/// Side of the title row that holds a label, with the pixels kept free there.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Align {
    Left { indent: i32 },
    Right { reserve: i32 },
}

/// Find the left edge of a label.
///
/// Parameters: frame - terminal; width - label width; thickness - border; align - side.
/// Returns: the X position, never left of the border.
pub fn label_x(frame: Area, width: i32, thickness: i32, align: Align) -> i32 {
    let left = frame.x + thickness;
    match align {
        Align::Left { indent } => left + indent.max(0),
        Align::Right { reserve } => left.max(frame.x + frame.width - thickness - reserve.max(0) - width),
    }
}
