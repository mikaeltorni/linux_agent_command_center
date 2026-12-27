//! Scale, position and hit-test AFK dashboard cards without owning session rows.

mod panel;
use serde::Deserialize;
use serde_json::{json, Number, Value};

const CARD_HEIGHT: f64 = 155.0;
const CARD_GAP: f64 = 20.0;
const SECTION_HEADING_HEIGHT: f64 = 24.0;

/// Group geometry sent by the Python drawing adapter.
#[derive(Debug, Deserialize)]
pub struct Section {
    label: String,
    count: usize,
}

/// One request from the Python card adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    Panel {
        width: Number,
        height: Number,
        windows: Vec<usize>,
        runtime: bool,
    },
    Layers {
        blocks: Vec<(Number, Number, String)>,
        fraction: Option<Number>,
        width: Number,
    },
    /// Choose card scale and column count.
    Grid {
        width: Number,
        scale: Number,
        sections: Vec<Section>,
        top: Number,
        footer_top: Number,
    },
    /// Place every card below its group's heading.
    Positions {
        sections: Vec<Section>,
        top: Number,
        scale: Number,
        columns: usize,
    },
    /// Find the first region containing a point.
    CardAt {
        regions: Vec<[Number; 4]>,
        x: Number,
        y: Number,
    },
}

/// Answer one card-geometry request.
/// Parameters: operation - decoded action and geometry.
/// Returns: panel bounds, progress layers, fitted scale, indexed positions, or a hit index.
pub fn answer(operation: Operation) -> Value {
    eprintln!("operation={operation:?}");
    let result = match operation {
        Operation::Panel { width, height, windows, runtime } => panel::layout(
            width.as_f64().unwrap_or_default(), height.as_f64().unwrap_or_default(), &windows, runtime,
        ),
        Operation::Layers { blocks, fraction, width } => panel::layers(
            &blocks, fraction.and_then(|n| n.as_f64()), width.as_f64().unwrap_or_default(),
        ),
        Operation::Grid {
            width,
            scale,
            sections,
            top,
            footer_top,
        } => json!(grid(
            width.as_f64().unwrap_or_default(),
            scale.as_f64().unwrap_or_default(),
            &sections,
            top.as_f64().unwrap_or_default(),
            footer_top.as_f64().unwrap_or_default(),
        )),
        Operation::Positions {
            sections,
            top,
            scale,
            columns,
        } => {
            if columns == 0 {
                let error = json!({"error": "columns must be positive"});
                eprintln!("{error}");
                return error;
            }
            json!(positions(
                &sections,
                top.as_f64().unwrap_or_default(),
                scale.as_f64().unwrap_or_default(),
                columns,
            ))
        }
        Operation::CardAt { regions, x, y } => json!(card_at(
            &regions,
            x.as_f64().unwrap_or_default(),
            y.as_f64().unwrap_or_default(),
        )),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("reply={reply}");
    reply
}

/// Choose the largest card scale that fits every group.
/// Parameters: width - viewport pixels; scale - preferred zoom; sections - group geometry;
/// top - first available pixel; footer_top - fixed panel start.
/// Returns: fitted scale and column count.
fn grid(width: f64, scale: f64, sections: &[Section], top: f64, footer_top: f64) -> (f64, usize) {
    eprintln!("afk::card_geometry::grid width={width} scale={scale} groups={} top={top} footer_top={footer_top}", sections.len());
    let largest = sections
        .iter()
        .map(|section| section.count)
        .max()
        .unwrap_or(1);
    let headings = sections
        .iter()
        .filter(|section| !section.label.is_empty())
        .count() as f64
        * SECTION_HEADING_HEIGHT;
    let breaks = sections.len().saturating_sub(1) as f64 * 2.0 * CARD_GAP;
    let mut best = (0.0, 1);
    for columns in 1..=largest {
        let rows: usize = sections
            .iter()
            .map(|section| section.count.div_ceil(columns))
            .sum();
        let required = headings
            + breaks
            + rows as f64 * CARD_HEIGHT
            + (rows as f64 - sections.len() as f64) * CARD_GAP;
        let candidate = scale
            .min(width / (96.0 + columns as f64 * 300.0))
            .min((footer_top - top) / required.max(1.0));
        if candidate > best.0 {
            best = (candidate, columns);
        }
        if candidate == scale {
            break;
        }
    }
    eprintln!("afk::card_geometry::grid result={best:?}");
    best
}

/// Place each group below the previous group's last row.
/// Parameters: sections - group geometry; top - starting pixel; scale - fitted zoom; columns - cards per row.
/// Returns: group/card indices, label, card index and positions.
fn positions(sections: &[Section], mut top: f64, scale: f64, columns: usize) -> Value {
    eprintln!(
        "afk::card_geometry::positions groups={} top={top} scale={scale} columns={columns}",
        sections.len()
    );
    let mut result = Vec::new();
    let stride = (CARD_HEIGHT * scale).trunc() as i64 + (CARD_GAP * scale).trunc() as i64;
    for (group_index, section) in sections.iter().enumerate() {
        let start = top
            + if section.label.is_empty() {
                0.0
            } else {
                SECTION_HEADING_HEIGHT * scale
            };
        for card_index in 0..section.count {
            result.push(json!([
                group_index,
                card_index,
                section.label,
                card_index,
                top,
                start + (card_index / columns) as f64 * stride as f64,
            ]));
        }
        top = start
            + section.count.div_ceil(columns) as f64 * stride as f64
            + (CARD_GAP * scale).trunc();
    }
    eprintln!("afk::card_geometry::positions count={}", result.len());
    Value::Array(result)
}

/// Find the first card box containing a point, including its edges.
/// Parameters: regions - `[x0, y0, x1, y1]` boxes; x, y - click coordinates.
/// Returns: the first matching region index, or None.
fn card_at(regions: &[[Number; 4]], x: f64, y: f64) -> Option<usize> {
    eprintln!(
        "afk::card_geometry::card_at regions={} x={x} y={y}",
        regions.len()
    );
    let result = regions.iter().position(|region| {
        let values = region
            .each_ref()
            .map(|value| value.as_f64().unwrap_or_default());
        values[0] <= x && x <= values[2] && values[1] <= y && y <= values[3]
    });
    eprintln!("afk::card_geometry::card_at result={result:?}");
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify scale fitting, group placement and inclusive hit edges.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn fits_places_and_hits_cards() {
        eprintln!("parameters=none");
        let sections = vec![
            Section {
                label: "WORK".into(),
                count: 2,
            },
            Section {
                label: String::new(),
                count: 1,
            },
        ];
        let (scale, columns) = grid(1200.0, 1.0, &sections, 10.0, 800.0);
        assert!(scale > 0.0 && columns >= 1);
        let placed = positions(&sections, 10.0, scale, columns);
        assert_eq!(placed.as_array().map_or(0, Vec::len), 3);
        let regions = vec![[
            Number::from(0),
            Number::from(0),
            Number::from(100),
            Number::from(100),
        ]];
        assert_eq!(card_at(&regions, 100.0, 100.0), Some(0));
        assert_eq!(card_at(&regions, 101.0, 100.0), None);
        eprintln!("None");
    }
}
