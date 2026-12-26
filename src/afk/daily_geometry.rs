//! Pure geometry decisions for AFK daily activity popups.

use serde::Deserialize;
use serde_json::{json, Number, Value};

/// One request from the Python daily-popup adapter.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Place a popup above or below its cell and clamp it to the screen.
    PopupGeometry {
        cell: [Number; 4],
        width: Number,
        height: Number,
        screen_width: Number,
        screen_height: Number,
        root_x: Number,
        root_y: Number,
    },
    /// Find the current box for an open popup's day.
    DayCellIndex { cells: Vec<Value>, day: Value },
}

/// Answer one daily-geometry request.
/// Parameters: operation - decoded action and arguments.
/// Returns: Tk geometry text or the original cell index, or an indexing error.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::PopupGeometry { .. } => "popup_geometry",
        Operation::DayCellIndex { .. } => "day_cell_index",
    };
    eprintln!("afk::daily_geometry::answer action={action}");
    let result = match operation {
        Operation::PopupGeometry {
            cell,
            width,
            height,
            screen_width,
            screen_height,
            root_x,
            root_y,
        } => Ok(json!(popup_geometry(
            &cell,
            width.as_f64().unwrap_or_default(),
            height.as_f64().unwrap_or_default(),
            screen_width.as_f64().unwrap_or_default(),
            screen_height.as_f64().unwrap_or_default(),
            root_x.as_f64().unwrap_or_default(),
            root_y.as_f64().unwrap_or_default(),
        ))),
        Operation::DayCellIndex { cells, day } => {
            day_cell_index(&cells, &day).map(|index| json!(index))
        }
    };
    let reply = match result {
        Ok(result) => json!({"result": result, "events": []}),
        Err(error) => json!({"error": error}),
    };
    eprintln!("afk::daily_geometry::answer replied=true");
    reply
}

/// Calculate clamped popup geometry from canvas and screen measurements.
/// Parameters: cell - x0, y0, x1, y1; width, height - popup size; screen_width, screen_height - display size; root_x, root_y - canvas origin.
/// Returns: Tk width/height/position geometry.
fn popup_geometry(
    cell: &[Number; 4],
    width: f64,
    height: f64,
    screen_width: f64,
    screen_height: f64,
    root_x: f64,
    root_y: f64,
) -> String {
    eprintln!("afk::daily_geometry::popup_geometry width={width} height={height}");
    let values = cell
        .each_ref()
        .map(|value| value.as_f64().unwrap_or_default());
    let [x0, y0, x1, y1] = values;
    let mut left = root_x + (x0 + x1) / 2.0 - width / 2.0;
    let mut top = root_y + y0 - height - 8.0;
    if top < 4.0 {
        top = root_y + y1 + 8.0;
    }
    left = left.min(screen_width - width - 4.0).max(4.0);
    top = top.min(screen_height - height - 4.0).max(4.0);
    let result = format!(
        "{}x{}+{}+{}",
        width as i64, height as i64, left as i64, top as i64
    );
    eprintln!("afk::daily_geometry::popup_geometry result={result:?}");
    result
}

/// Find the first cell whose fifth field equals the open popup day.
/// Parameters: cells - published cell boxes; day - selected day value.
/// Returns: the original cell index, None, or an error when a reached cell has no fifth field.
fn day_cell_index(cells: &[Value], day: &Value) -> Result<Option<usize>, String> {
    eprintln!("afk::daily_geometry::day_cell_index cells={}", cells.len());
    let mut result = None;
    for (index, cell) in cells.iter().enumerate() {
        let field = cell
            .get(4)
            .ok_or_else(|| "list index out of range".to_owned())?;
        if field == day {
            result = Some(index);
            break;
        }
    }
    eprintln!("afk::daily_geometry::day_cell_index result={result:?}");
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Verify above/below placement, clamping, and day-cell indices.
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn preserves_daily_popup_geometry() {
        eprintln!("parameters=none");
        let cell = [
            Number::from(100),
            Number::from(200),
            Number::from(180),
            Number::from(240),
        ];
        assert_eq!(
            popup_geometry(&cell, 200.0, 100.0, 1000.0, 800.0, 50.0, 60.0),
            "200x100+90+152"
        );
        let cells = vec![
            json!([0, 0, 20, 20, "2026-01-01"]),
            json!([20, 20, 40, 40, "2026-01-02"]),
        ];
        assert_eq!(
            day_cell_index(&cells, &json!("2026-01-02")).unwrap(),
            Some(1)
        );
        assert_eq!(day_cell_index(&cells, &json!("2026-01-03")).unwrap(), None);
        let short = vec![json!([0, 0, 1, 1])];
        assert!(day_cell_index(&short, &json!("day")).is_err());
        let matching_then_short = vec![json!([0, 0, 1, 1, "day"]), json!([0, 0, 1, 1])];
        assert_eq!(
            day_cell_index(&matching_then_short, &json!("day")).unwrap(),
            Some(0)
        );
        eprintln!("None");
    }
}
