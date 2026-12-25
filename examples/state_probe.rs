//! Test-only access to the shared state library. It is never installed.
use acc_tools::antigravity_hook::{self, Launch};
use acc_tools::quota::{accounts::Account, antigravity, occupancy, Worker};
use acc_tools::state::{home_dir, registry, store};
use acc_tools::workflow::{checkpoint, progress};
use acc_tools::tracker::{queue, scan::own_commands, Tracker};
use serde_json::{json, Map, Value};
use std::io::{self, BufRead};
use std::path::Path;

/// Run one library call for each JSON line on standard input.
/// Parameters: none; each line holds `op` and its arguments.
/// Returns: nothing, or the first input error. Prints one JSON result for each line.
fn main() -> io::Result<()> {
    for line in io::stdin().lock().lines() {
        let request: Map<String, Value> = serde_json::from_str(&line?)?;
        println!("{}", call(&request).unwrap_or_else(|error| json!({"error": error.to_string()})));
    }
    Ok(())
}

/// Dispatch one library call.
/// Parameters: request - operation and arguments.
/// Returns: its JSON result, or a file error.
fn call(request: &Map<String, Value>) -> io::Result<Value> {
    let text = |key: &str| request.get(key).and_then(Value::as_str).unwrap_or("");
    let flag = |key: &str| request.get(key).and_then(Value::as_bool).unwrap_or(false);
    let number = |key: &str| request.get(key).and_then(Value::as_f64).unwrap_or(0.0);
    let path = Path::new(text("path"));
    Ok(match text("op") {
        "increment" => {
            for _ in 0..number("count") as u32 {
                store::update(path, Path::new(text("lock")), |document| {
                    let count = document.get(text("key")).and_then(Value::as_u64).unwrap_or(0);
                    document.insert(text("key").into(), (count + 1).into());
                    true
                })?;
            }
            Value::Null
        }
        "rewrite" => store::update(path, Path::new(text("lock")), |_| true)?.into(),
        "bind" => registry::bind_runtime(path, text("id"), text("runtime"), None)?.into(),
        "request" => checkpoint::record_request(path, &checkpoint::Prompt {
            submitted_at: number("at"),
            mode: text("mode").into(),
            turn_id: text("turn").into(),
            recovered_plan: request.get("recovered").and_then(Value::as_i64),
            new_plan: flag("new_plan"),
            steering: flag("steering"),
            text: text("prompt").into(),
            retain_plan: flag("retain"),
        })?.into(),
        "completion" => checkpoint::record_completion(path, number("at"), text("outcome"), flag("shutdown"))?.into(),
        "progress" => {
            let p = progress::read(path);
            let steps: Vec<Value> = p.tables.steps.iter()
                .map(|s| json!([s.number, s.phase, s.action, s.status, s.evidence, s.feature, s.stage])).collect();
            let tasks: Vec<Value> = p.tables.tasks.iter().map(|t| json!([t.name, t.status])).collect();
            json!([tasks, steps, p.awaiting_update, p.ended, p.unreported, p.skip_reason, p.mode, p.state, p.task_pending, p.checkpoint_due])
        }
        "antigravity" => {
            let launch = Launch {
                root: path.to_path_buf(),
                token: text("token").into(),
                tracker: home_dir().join(".local/bin/codex-agent-tracker"),
                hook: flag("hook"),
                hooks_enabled: !flag("status_only"),
            };
            antigravity_hook::handle(&launch, request["payload"].to_string().as_bytes(), number("at"))?;
            Value::Null
        }
        "in_use" => {
            let tracker = Tracker { root: path.to_path_buf(), ..Tracker::from_env() };
            occupancy::account_in_use(&tracker, &Account { id: 1, home: text("home").into() }, &own_commands())?.into()
        }
        "quota" => {
            // One worker sees every step; each step has its own clock and published status.
            let tracker = Tracker { root: path.to_path_buf(), ..Tracker::from_env() };
            let mut worker = Worker::new(tracker.clone(), text("program").into(), path.to_path_buf());
            let mut attempts = Vec::new();
            for step in request.get("steps").and_then(Value::as_array).into_iter().flatten() {
                let now = step["now"].as_f64().unwrap_or_default();
                std::fs::write(Path::new(text("status")), step["status"].to_string())?;
                worker.check_codex(now)?;
                antigravity::check(&tracker, now)?;
                attempts.push(json!([store::read(&path.join("auto-rate-limit-attempts.json"))?, store::read(&path.join("antigravity-rate-limit-attempts.json"))?]));
            }
            attempts.into()
        }
        "settle" => {
            let tracker = Tracker { root: path.to_path_buf(), ..Tracker::from_env() };
            tracker.update(|state| queue::settle(&tracker, state))?;
            Value::Null
        }
        other => return Err(io::Error::new(io::ErrorKind::InvalidInput, other.to_string())),
    })
}
