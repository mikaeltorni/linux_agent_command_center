//! Text shown beside a dashboard card's progress bar.
use serde_json::Value;

/// Accept measured counts only for a published plan.
/// Parameters: workflow - published workflow metadata.
/// Returns: completed and total steps when usable.
fn counts(workflow: &Value) -> Option<(u64, u64)> {
    eprintln!("workflow=<redacted>");
    let result = match (
        workflow["available"].as_bool(),
        workflow["completed"].as_u64(),
        workflow["total"].as_u64(),
    ) {
        (Some(true), Some(done), Some(total)) if total > 0 && done <= total => Some((done, total)),
        _ => None,
    };
    eprintln!("result={result:?}");
    result
}

/// Present measured steps and round estimates up to whole minutes.
/// Parameters: workflow - published plan, estimated - estimate is ready, seconds - time remaining.
/// Returns: label, optional completion fraction and time estimate.
pub fn progress(
    workflow: &Value,
    estimated: bool,
    seconds: Option<f64>,
) -> (String, Option<f64>, String) {
    eprintln!("workflow=<redacted> estimated={estimated} seconds={seconds:?}");
    let mut label = workflow["label"]
        .as_str()
        .filter(|s| !s.is_empty())
        .unwrap_or("Awaiting plan")
        .to_owned();
    let fraction = counts(workflow).map(|(done, total)| {
        label.push_str(&format!("  ·  {done} / {total}"));
        done as f64 / total as f64
    });
    let eta = match seconds {
        Some(s) if estimated && s.is_finite() && s >= 0.0 => {
            let minutes = (s / 60.0).ceil().max(1.0) as u64;
            if minutes >= 60 {
                format!("~{}h {}m left", minutes / 60, minutes % 60)
            } else {
                format!("~{minutes}m left")
            }
        }
        _ => "Estimating time".to_owned(),
    };
    eprintln!("result=(<redacted label>, {fraction:?}, {eta:?})");
    (label, fraction, eta)
}

/// Format the age of a running session.
/// Parameters: seconds - whole seconds since launch.
/// Returns: compact duration or no label for a future start.
pub fn elapsed(seconds: i64) -> Option<String> {
    eprintln!("seconds={seconds}");
    let result = match seconds {
        3600.. => Some(format!("{}h {:02}m", seconds / 3600, seconds % 3600 / 60)),
        60.. => Some(format!("{}m {:02}s", seconds / 60, seconds % 60)),
        0.. => Some(format!("{seconds}s")),
        _ => None,
    };
    eprintln!("result={result:?}");
    result
}
