//! Compute header, usage rows and footer bounds before fitting the card grid.
use serde_json::{json, Number, Value};

/// Fit quota labels and two-column time windows while keeping space for one card.
/// Parameters: width - viewport width; height - viewport height; windows - window count per provider; runtime - expanded activity footer.
/// Returns: panel scale, header and footer boundaries and per-provider coordinates.
pub(super) fn layout(width: f64, height: f64, windows: &[usize], runtime: bool) -> Value {
    eprintln!("width={width} height={height} windows={windows:?} runtime={runtime}");
    let mut rows = 0;
    let offsets: Vec<_> = windows
        .iter()
        .map(|count| {
            let start = rows;
            rows += count.div_ceil(2).max(1);
            start
        })
        .collect();
    let stride = 26.0;
    let usage = stride * rows as f64;
    let header = 162.0 + usage;
    let footer = if runtime { 300.0 } else { 230.0 };
    let scale = (width / 1600.0)
        .clamp(1.0, 2.0)
        .min(width / 800.0)
        .min(height / 600.0)
        .max(0.1)
        .min(height / (header + footer + super::CARD_HEIGHT));
    let left = 200.0 * scale;
    let column = ((width - 48.0 * scale - left - 16.0 * scale) / 2.0).max(1.0);
    let lines: Vec<_> = offsets
        .iter()
        .zip(windows)
        .map(|(start, count)| {
            let y = (128.0 + stride * *start as f64) * scale;
            let points: Vec<_> = (0..*count)
                .map(|i| {
                    (
                        left + (i % 2) as f64 * (column + 16.0 * scale),
                        y + (i / 2) as f64 * stride * scale,
                    )
                })
                .collect();
            (y, points)
        })
        .collect();
    let result = json!({
        "scale": scale, "top": (header * scale) as i64, "footer": height - footer * scale,
        "rate_top": 97.0 * scale, "rate_bottom": (134.0 + usage) * scale,
        "column": column, "lines": lines
    });
    eprintln!("result={result}");
    result
}

/// Describe each card progress layer in drawing order.
/// Parameters: blocks - workflow segments; fraction - optional progress; width - card width.
/// Returns: ordered horizontal bounds, optional field fill and bar color.
pub(super) fn layers(blocks: &[(Number, Number, String)], fraction: Option<f64>, width: f64) -> Value {
    eprintln!("blocks={blocks:?} fraction={fraction:?} width={width}");
    let mut layers = Vec::new();
    if blocks.is_empty() {
        layers.push(json!([0, width, null, "#303440"]));
        if let Some(done) = fraction.filter(|f| *f > 0.0) {
            layers.push(json!([0, width * done, "#453b27", "#ffc64f"]));
        }
    }
    for (start, end, color) in blocks {
        let field = match color.as_str() {
            "#5ca8ff" => "#1b344e",
            "#ae81ff" => "#322b4a",
            "#37d3be" => "#173d3c",
            "#eeab57" => "#443524",
            "#ffc64f" => "#453b27",
            "#484d59" => "#242c39",
            _ => "#192534",
        };
        layers.push(json!([start, end, field, color]));
    }
    let result = Value::Array(layers);
    eprintln!("result={result}");
    result
}
