//! Capture and restore X11 desktop windows across standby and login.
mod desktop;
mod sessions;

use desktop::{Desktop, Placement, Rect};
use serde::Deserialize;
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::io::Read;
use std::process::ExitCode;

type Snapshot = (i32, Option<String>, Option<Rect>, Rect, bool, bool);

#[derive(Deserialize)]
struct Target {
    monitor: Option<Rect>,
    workspace: Option<i32>,
    placement: Placement,
}

enum Request {
    Capture,
    Restore(HashMap<String, Snapshot>),
    Describe,
    Place(Vec<(String, Target)>),
}

/// Decode the complete request before opening X11 or changing any window.
/// Parameters: mode - optional login operation; input - serialized positions on stdin.
/// Returns: a typed request or a JSON decoding error.
fn parse(mode: &str, input: &str) -> serde_json::Result<Request> {
    eprintln!("mode={mode} input=<redacted>");
    let request = match mode {
        "describe" => Request::Describe,
        "place" => {
            let records: Map<String, Value> = serde_json::from_str(input)?;
            let targets = records
                .into_iter()
                .map(|(xid, row)| serde_json::from_value(row).map(|target| (xid, target)))
                .collect::<serde_json::Result<Vec<_>>>()?;
            Request::Place(targets)
        }
        // The original helper accepted any other selector as standby mode.
        _ if input.is_empty() => Request::Capture,
        _ => match serde_json::from_str(input)? {
            Some(records) => Request::Restore(records),
            None => Request::Capture,
        },
    };
    eprintln!("result=<redacted request>");
    Ok(request)
}

/// Find the monitor with the largest positive overlap, retaining the first tie.
/// Parameters: frame - window rectangle; monitors - current physical display bounds.
/// Returns: the matching rectangle or None for a fully off-screen window.
fn monitor_for(frame: Rect, monitors: &[Rect]) -> Option<Rect> {
    eprintln!("frame={frame:?} monitors={monitors:?}");
    let [x, y, width, height] = frame.map(i64::from);
    let mut area = 0;
    let mut best = None;
    for monitor in monitors {
        let [left, top, w, h] = monitor.map(i64::from);
        let dx = ((x + width).min(left + w) - x.max(left)).max(0);
        let dy = ((y + height).min(top + h) - y.max(top)).max(0);
        if dx * dy > area {
            area = dx * dy;
            best = Some(*monitor);
        }
    }
    eprintln!("result={best:?}");
    best
}

/// Require a still-present monitor before either kind of restoration.
/// Parameters: saved - previous monitor; monitors - currently attached rectangles.
/// Returns: true when the target has returned at its original coordinates.
fn available(saved: Option<Rect>, monitors: &[Rect]) -> bool {
    eprintln!("saved={saved:?} monitors={monitors:?}");
    let result = saved.is_some_and(|rect| monitors.contains(&rect));
    eprintln!("result={result}");
    result
}

/// Capture task-list windows without revealing their titles.
/// Parameters: desktop - initialized GTK desktop.
/// Returns: standby records indexed by X11 ID.
fn capture(desktop: &Desktop) -> Value {
    eprintln!("desktop={desktop:p}");
    let mut records = Map::new();
    for window in desktop.windows(false) {
        let (pid, group) = window.identity();
        let (frame, maximized, fullscreen) = window.placement();
        let monitor = monitor_for(frame, &desktop.monitors);
        records.insert(
            window.xid,
            json!([pid, group, monitor, frame, maximized, fullscreen]),
        );
    }
    eprintln!("result={} records", records.len());
    Value::Object(records)
}

/// Restore only surviving windows belonging to the original client.
/// Parameters: desktop - current desktop; records - saved standby placements.
/// Returns: an empty JSON object after issuing the placement requests.
fn restore(desktop: &Desktop, records: &HashMap<String, Snapshot>) -> Value {
    eprintln!("desktop={desktop:p} records=<redacted>");
    for window in desktop.windows(false) {
        if let Some((pid, group, monitor, frame, maximized, fullscreen)) = records.get(&window.xid)
        {
            let identity = window.identity();
            if identity.0 == *pid && identity.1 == *group && available(*monitor, &desktop.monitors)
            {
                window.restore((*frame, *maximized, *fullscreen));
            }
        }
    }
    eprintln!("result={{}}");
    json!({})
}

/// Describe normal windows for matching after a login.
/// Parameters: desktop - initialized GTK desktop.
/// Returns: monitor rectangles and window records keyed by X11 ID.
fn describe(desktop: &Desktop) -> Value {
    eprintln!("desktop={desktop:p}");
    let sessions = sessions::by_window();
    let mut records = Map::new();
    for window in desktop.windows(true) {
        let (app, title) = window.labels();
        let key = sessions
            .get(&window.xid)
            .filter(|name| !name.is_empty())
            .map_or(app, |name| format!("tmux:{name}"));
        let placement = window.placement();
        let monitor = monitor_for(placement.0, &desktop.monitors);
        let record = json!({"key": key, "title": title, "workspace": window.workspace(),
            "monitor": monitor, "placement": placement});
        records.insert(window.xid, record);
    }
    let reply = json!({"monitors": desktop.monitors, "windows": records});
    eprintln!("result=<redacted desktop>");
    reply
}

/// Place the matched login windows on their saved workspaces and monitors.
/// Parameters: desktop - current desktop; targets - ordered X11 IDs and destinations.
/// Returns: the IDs whose saved monitor and window were present.
fn place(desktop: &Desktop, targets: Vec<(String, Target)>) -> Value {
    eprintln!("desktop={desktop:p} targets=<redacted>");
    let windows: HashMap<_, _> = desktop
        .windows(true)
        .into_iter()
        .map(|window| (window.xid.clone(), window))
        .collect();
    let mut placed = Vec::new();
    for (xid, target) in targets {
        if let Some(window) = windows.get(&xid) {
            if available(target.monitor, &desktop.monitors) {
                window.move_workspace(target.workspace);
                window.restore(target.placement);
                placed.push(Value::String(xid));
            }
        }
    }
    eprintln!("result={placed:?}");
    Value::Array(placed)
}

/// Run one request without persisting any sensitive desktop state.
/// Parameters: none.
/// Returns: success after writing the JSON reply, failure for invalid data or unavailable X11.
fn main() -> ExitCode {
    eprintln!("parameters=none");
    let outcome = (|| -> Result<Value, String> {
        let mode = std::env::args().nth(1).unwrap_or_default();
        let mut input = String::new();
        std::io::stdin()
            .read_to_string(&mut input)
            .map_err(|error| error.to_string())?;
        let request = parse(&mode, &input).map_err(|_| "invalid window positions")?;
        let desktop = Desktop::open()?;
        let reply = match request {
            Request::Capture => capture(&desktop),
            Request::Restore(records) => restore(&desktop, &records),
            Request::Describe => describe(&desktop),
            Request::Place(targets) => place(&desktop, targets),
        };
        desktop.sync();
        Ok(reply)
    })();
    let status = match outcome {
        Ok(reply) => {
            println!("{reply}");
            ExitCode::SUCCESS
        }
        Err(message) => {
            eprintln!("acc-afk-windows: {message}");
            ExitCode::FAILURE
        }
    };
    eprintln!("result={status:?}");
    status
}
