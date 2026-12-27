//! Pure presentation helpers for AFK cards and daily activity.

use crate::pytext;
use serde::Deserialize;
use serde_json::{json, Number, Value};
use std::collections::BTreeMap;

/// Active Antigravity row supplied by the protected phase adapter.
#[derive(Debug, Deserialize)]
pub struct PoolRow {
    kind: String,
    model: String,
    active: bool,
}

/// One request from the Python presentation adapters.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Resolve a category badge with a supplied shared palette.
    CategoryBadge {
        category: String,
        color: String,
        palette: BTreeMap<String, String>,
    },
    /// Composite one meter tint over a cell color.
    BlendMeterTint { cell_rgb: [i64; 3], tint: [i64; 3] },
    /// Find the first five-field cell box containing a point.
    DayCellAt {
        cells: Vec<Value>,
        x: Number,
        y: Number,
    },
    /// Classify active Antigravity quota pools.
    ActivePools { rows: Vec<PoolRow> },
}

/// Answer one presentation-helper request.
/// Parameters: operation - decoded action and arguments.
/// Returns: the helper's JSON-compatible result.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::CategoryBadge { .. } => "category_badge",
        Operation::BlendMeterTint { .. } => "blend_meter_tint",
        Operation::DayCellAt { .. } => "day_cell_at",
        Operation::ActivePools { .. } => "active_pools",
    };
    eprintln!("afk::presentation::answer action={action}");
    let result = match operation {
        Operation::CategoryBadge {
            category,
            color,
            palette,
        } => {
            json!(category_badge(&category, &color, &palette))
        }
        Operation::BlendMeterTint { cell_rgb, tint } => json!(blend_meter_tint(&cell_rgb, &tint)),
        Operation::DayCellAt { cells, x, y } => json!(day_cell_at(
            &cells,
            x.as_f64().unwrap_or_default(),
            y.as_f64().unwrap_or_default(),
        )),
        Operation::ActivePools { rows } => json!(active_pools(&rows)),
    };
    let reply = json!({"result": result, "events": []});
    eprintln!("afk::presentation::answer replied=true");
    reply
}

/// Resolve a normalized category badge with a shared palette fallback.
/// Parameters: category - published name; color - published hex without `#`; palette - shared colors.
/// Returns: uppercase badge and color, or two empty strings when uncategorized.
fn category_badge(
    category: &str,
    color: &str,
    palette: &BTreeMap<String, String>,
) -> (String, String) {
    eprintln!("afk::presentation::category_badge category={category:?} color=<redacted>");
    let category = pytext::strip(category).to_lowercase();
    let color = pytext::strip(color);
    if !palette.contains_key(&category) {
        eprintln!("afk::presentation::category_badge result=empty");
        return (String::new(), String::new());
    }
    let resolved = if color.len() == 6 && color.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        color.to_owned()
    } else {
        palette[&category].clone()
    };
    let result = (category.to_uppercase(), format!("#{resolved}"));
    eprintln!("afk::presentation::category_badge result={result:?}");
    result
}

/// Composite one meter tint over a day cell at 32 percent.
/// Parameters: cell_rgb - cell channels; tint - meter channels.
/// Returns: three ties-to-even rounded channels.
pub(super) fn blend_meter_tint(cell_rgb: &[i64; 3], tint: &[i64; 3]) -> [i64; 3] {
    eprintln!("afk::presentation::blend_meter_tint cell_rgb={cell_rgb:?} tint={tint:?}");
    let mut result = [0; 3];
    for index in 0..3 {
        result[index] =
            (cell_rgb[index] as f64 * 0.68 + tint[index] as f64 * 0.32).round_ties_even() as i64;
    }
    eprintln!("afk::presentation::blend_meter_tint result={result:?}");
    result
}

/// Find the first five-field cell box containing a point, including its edges.
/// Parameters: cells - candidate boxes; x, y - canvas coordinates.
/// Returns: the original cell index, or None.
fn day_cell_at(cells: &[Value], x: f64, y: f64) -> Option<usize> {
    eprintln!(
        "afk::presentation::day_cell_at cells={} x={x} y={y}",
        cells.len()
    );
    let result = cells.iter().position(|cell| {
        let Some(box_) = cell.as_array().filter(|box_| box_.len() == 5) else {
            return false;
        };
        let values: Option<Vec<f64>> = box_[..4]
            .iter()
            .map(|value| value.as_number()?.as_f64())
            .collect();
        let Some([x0, y0, x1, y1]) = values.as_deref() else {
            return false;
        };
        *x0 <= x && x <= *x1 && *y0 <= y && y <= *y1
    });
    eprintln!("afk::presentation::day_cell_at result={result:?}");
    result
}

/// Classify active Antigravity quota pools from normalized model names.
/// Parameters: rows - kind, model and protected active-phase decision per row.
/// Returns: sorted unique pool names.
fn active_pools(rows: &[PoolRow]) -> Vec<&'static str> {
    eprintln!("afk::presentation::active_pools rows={}", rows.len());
    let mut pools = Vec::new();
    for row in rows {
        if pytext::strip(&row.kind).to_lowercase() != "antigravity" || !row.active {
            continue;
        }
        let model = pytext::strip(&row.model).to_lowercase();
        if model.is_empty() {
            for pool in ["claude_gpt", "gemini"] {
                if !pools.contains(&pool) {
                    pools.push(pool);
                }
            }
        } else {
            let pool = if model.starts_with("claude") || model.starts_with("gpt") {
                "claude_gpt"
            } else {
                "gemini"
            };
            if !pools.contains(&pool) {
                pools.push(pool);
            }
        }
    }
    pools.sort_unstable();
    eprintln!("afk::presentation::active_pools result={pools:?}");
    pools
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify palette fallback, tint rounding, cell identity indices and pool classes.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn preserves_presentation_decisions() {
        eprintln!("parameters=none");
        let palette = BTreeMap::from([("config".into(), "fbbf24".into())]);
        assert_eq!(
            category_badge(" config ", "bogus", &palette),
            ("CONFIG".into(), "#fbbf24".into())
        );
        assert_eq!(
            blend_meter_tint(&[100, 150, 200], &[80, 100, 190]),
            [94, 134, 197]
        );
        let cells = vec![
            json!([0, 0, 50, 50, "day"]),
            json!([0, 0, 1, 1]),
            Value::Null,
        ];
        assert_eq!(day_cell_at(&cells, 50.0, 50.0), Some(0));
        assert_eq!(day_cell_at(&cells, 100.0, 100.0), None);
        eprintln!("None");
    }
}
