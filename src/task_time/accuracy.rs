//! Compares recorded forecasts with the time the work took. The history is only read.
use super::cohort::median;
use super::pace::{quartiles, sum};
use super::MIN_SAMPLES;
use rusqlite::{Connection, OpenFlags, Row};
use serde::Serialize;
use std::collections::{BTreeMap, HashMap};
use std::path::Path;

const MINUTE: f64 = 60.0;

/// One displayed forecast with its measured outcome.
struct Forecast {
    task: String,
    done: i64,
    bucket: String,
    history_kind: String,
    point: Point,
}

/// Predicted and measured seconds.
#[derive(Clone, Copy)]
struct Point {
    predicted: f64,
    actual: f64,
}

/// One verified action of a completed workflow.
struct Stage {
    task: String,
    owner: String,
    seconds: f64,
}

/// Accuracy of a group of forecasts. Fields are in the order of the JSON report.
#[derive(Serialize)]
pub struct Metrics {
    median_absolute_error_seconds: Option<f64>,
    median_predicted_actual_ratio: Option<f64>,
    median_relative_error: Option<f64>,
    overestimated_share: Option<f64>,
    points: usize,
    within_five_minutes_share: Option<f64>,
    within_two_minutes_share: Option<f64>,
}

/// Accuracy of the displayed forecasts.
#[derive(Serialize)]
pub struct Forecasts {
    by_bucket: BTreeMap<String, Metrics>,
    by_history_kind: BTreeMap<String, Metrics>,
    first_forecast: Metrics,
    overall: Metrics,
    rows: usize,
    tasks: usize,
    usable_rows: usize,
    zero_actual_rows: usize,
    zero_prediction_rows: usize,
}

/// Accuracy of the stage targets when each task is predicted from the others.
#[derive(Serialize)]
pub struct Replay {
    progress_points: usize,
    tasks: usize,
    typical_median: Metrics,
    upper_quartile: Metrics,
}

/// The whole evaluation.
#[derive(Serialize)]
pub struct Report {
    forecasts: Forecasts,
    stage_replay: Replay,
    state_dir: String,
}

/// Evaluate a history file.
/// Parameters: state_dir - folder shown in the report; history - SQLite file.
/// Returns: the evaluation; a missing or unreadable history has no points.
pub fn evaluate(state_dir: &Path, history: &Path) -> Report {
    Report {
        forecasts: forecasts(history),
        stage_replay: replay(&stages(history)),
        state_dir: state_dir.display().to_string(),
    }
}

/// Run one query without creating or changing the file.
/// Parameters: path - SQLite file; query - SELECT statement; read - row reader.
/// Returns: the rows, or none when the history cannot be read.
fn rows<T>(path: &Path, query: &str, read: fn(&Row) -> rusqlite::Result<T>) -> Vec<T> {
    if !path.is_file() {
        return Vec::new();
    }
    let load = || -> rusqlite::Result<Vec<T>> {
        let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let mut statement = db.prepare(query)?;
        let found = statement.query_map([], |row| read(row))?.collect();
        found
    };
    load().unwrap_or_else(|error| {
        eprintln!("cannot read {}: {error}", path.display());
        Vec::new()
    })
}

/// Measure the displayed forecasts.
/// Parameters: path - SQLite file.
/// Returns: accuracy of all forecasts and of each group.
fn forecasts(path: &Path) -> Forecasts {
    let query = "SELECT task_key, done, bucket, history_kind, predicted_seconds, actual_seconds FROM forecasts \
                 WHERE predicted_seconds IS NOT NULL AND actual_seconds IS NOT NULL \
                 ORDER BY task_key, done, recorded_at";
    let all = rows(path, query, |row| {
        let name = |index| -> rusqlite::Result<String> {
            let text: Option<String> = row.get(index)?;
            Ok(text.filter(|text| !text.is_empty()).unwrap_or_else(|| "unknown".into()))
        };
        Ok(Forecast {
            task: row.get(0)?,
            done: row.get::<_, Option<i64>>(1)?.unwrap_or(0),
            bucket: name(2)?,
            history_kind: name(3)?,
            point: Point { predicted: row.get(4)?, actual: row.get(5)? },
        })
    });
    let count = all.len();
    let (measured, no_actual): (Vec<_>, Vec<_>) = all.into_iter().partition(|row| row.point.actual > 0.0);
    let (usable, no_prediction): (Vec<_>, Vec<_>) = measured.into_iter().partition(|row| row.point.predicted > 0.0);
    let mut first: HashMap<&str, &Forecast> = HashMap::new();
    for row in &usable {
        let kept = first.entry(&row.task).or_insert(row);
        if row.done < kept.done {
            *kept = row;
        }
    }
    let group = |field: fn(&Forecast) -> &String| {
        let mut groups: BTreeMap<String, Vec<Point>> = BTreeMap::new();
        for row in &usable {
            groups.entry(field(row).clone()).or_default().push(row.point);
        }
        groups.into_iter().map(|(name, points)| (name, metrics(&points))).collect()
    };
    Forecasts {
        by_bucket: group(|row| &row.bucket),
        by_history_kind: group(|row| &row.history_kind),
        first_forecast: metrics(&first.values().map(|row| row.point).collect::<Vec<_>>()),
        overall: metrics(&usable.iter().map(|row| row.point).collect::<Vec<_>>()),
        rows: count,
        tasks: first.len(),
        usable_rows: usable.len(),
        zero_actual_rows: no_actual.len(),
        zero_prediction_rows: no_prediction.len(),
    }
}

/// Read the verified actions.
/// Parameters: path - SQLite file.
/// Returns: the actions in task and plan order.
fn stages(path: &Path) -> Vec<Stage> {
    let query = "SELECT task_key, owner, seconds FROM stage_samples \
                 WHERE verified=1 ORDER BY task_key, action_index";
    rows(path, query, |row| Ok(Stage { task: row.get(0)?, owner: row.get(1)?, seconds: row.get(2)? }))
}

/// Predict the rest of each task at every action from the other tasks.
/// Parameters: stages - verified actions in task and plan order.
/// Returns: accuracy of the typical and the cautious target.
fn replay(stages: &[Stage]) -> Replay {
    let mut by_owner: HashMap<&str, BTreeMap<&str, Vec<f64>>> = HashMap::new();
    let mut by_task: BTreeMap<&str, Vec<&Stage>> = BTreeMap::new();
    for stage in stages {
        by_owner.entry(&stage.owner).or_default().entry(&stage.task).or_default().push(stage.seconds);
        by_task.entry(&stage.task).or_default().push(stage);
    }
    let by_owner: HashMap<&str, Vec<(&str, f64)>> = by_owner
        .into_iter()
        .map(|(owner, tasks)| (owner, tasks.into_iter().map(|(task, seconds)| (task, median(&seconds))).collect()))
        .collect();
    // An owner seen in too few other tasks costs as much as the median action.
    let fallback = if stages.is_empty() { 0.0 } else { median(&stages.iter().map(|stage| stage.seconds).collect::<Vec<_>>()) };
    let (mut typical, mut upper) = (Vec::new(), Vec::new());
    for (task, actions) in &by_task {
        let targets: HashMap<&str, (f64, f64)> = by_owner
            .iter()
            .filter_map(|(owner, tasks)| {
                let others: Vec<f64> = tasks.iter().filter(|(other, _)| other != task).map(|(_, value)| *value).collect();
                (others.len() >= MIN_SAMPLES).then(|| (*owner, (median(&others), quartiles(&others).1)))
            })
            .collect();
        let costs: Vec<(f64, f64)> =
            actions.iter().map(|action| *targets.get(action.owner.as_str()).unwrap_or(&(fallback, fallback))).collect();
        for index in 0..actions.len() {
            let actual = sum(actions[index..].iter().map(|action| action.seconds));
            if actual <= 0.0 {
                continue;
            }
            let predictions = [
                (&mut typical, sum(costs[index..].iter().map(|cost| cost.0))),
                (&mut upper, sum(costs[index..].iter().map(|cost| cost.1))),
            ];
            for (points, predicted) in predictions {
                if predicted > 0.0 {
                    points.push(Point { predicted, actual });
                }
            }
        }
    }
    Replay {
        progress_points: typical.len(),
        tasks: by_task.len(),
        typical_median: metrics(&typical),
        upper_quartile: metrics(&upper),
    }
}

/// Summarize forecasts.
/// Parameters: points - forecasts with positive times.
/// Returns: medians and shares, which are empty without points.
fn metrics(points: &[Point]) -> Metrics {
    let error = |point: &Point| (point.actual - point.predicted).abs();
    let middle = |value: &dyn Fn(&Point) -> f64| (!points.is_empty()).then(|| median(&points.iter().map(value).collect::<Vec<_>>()));
    let share = |test: &dyn Fn(&Point) -> bool| {
        (!points.is_empty()).then(|| points.iter().filter(|point| test(point)).count() as f64 / points.len() as f64)
    };
    Metrics {
        median_absolute_error_seconds: middle(&error),
        median_predicted_actual_ratio: middle(&|point| point.predicted / point.actual),
        median_relative_error: middle(&|point| error(point) / point.actual),
        overestimated_share: share(&|point| point.predicted > point.actual),
        points: points.len(),
        within_five_minutes_share: share(&|point| error(point) <= 5.0 * MINUTE),
        within_two_minutes_share: share(&|point| error(point) <= 2.0 * MINUTE),
    }
}

impl Report {
    /// Write the report as text.
    /// Parameters: self - evaluation.
    /// Returns: the lines, each ending with a newline.
    pub fn text(&self) -> String {
        let (summary, replay) = (&self.forecasts, &self.stage_replay);
        let mut lines = vec![
            format!("Task estimate accuracy for {}", self.state_dir),
            format!(
                "forecast rows={} usable={} tasks={} zero actual={} zero prediction={}",
                summary.rows, summary.usable_rows, summary.tasks, summary.zero_actual_rows, summary.zero_prediction_rows
            ),
            summary.overall.line("all forecasts"),
            summary.first_forecast.line("first forecast per task"),
        ];
        lines.extend(summary.by_history_kind.iter().map(|(name, group)| group.line(&format!("model {name}"))));
        lines.extend(summary.by_bucket.iter().map(|(name, group)| group.line(&format!("bucket {name}"))));
        lines.push(format!("stage replay tasks={} progress points={}", replay.tasks, replay.progress_points));
        lines.push(replay.upper_quartile.line("upper quartile targets"));
        lines.push(replay.typical_median.line("typical median targets"));
        lines.join("\n") + "\n"
    }
}

impl Metrics {
    /// Write one line of the report.
    /// Parameters: self - accuracy; label - name of the group.
    /// Returns: the line without a newline.
    fn line(&self, label: &str) -> String {
        if self.points == 0 {
            return format!("{label}: no completed forecasts");
        }
        let percent = |share: Option<f64>| share.unwrap_or_default() * 100.0;
        format!(
            "{label}: n={} median predicted/actual={:.2} median relative error={:.0}% median abs error={:.1}m \
             overestimated={:.0}% within 2m={:.0}% within 5m={:.0}%",
            self.points,
            self.median_predicted_actual_ratio.unwrap_or_default(),
            percent(self.median_relative_error),
            self.median_absolute_error_seconds.unwrap_or_default() / MINUTE,
            percent(self.overestimated_share),
            percent(self.within_two_minutes_share),
            percent(self.within_five_minutes_share),
        )
    }
}
