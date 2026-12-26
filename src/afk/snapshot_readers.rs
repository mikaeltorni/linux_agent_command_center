use crate::pytext;
use serde::Deserialize;
use serde_json::{json, Value};
use std::process::Command;
use std::time::Duration;

/// One external desktop-reader request from the Python compatibility facade.
#[derive(Debug, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum Operation {
    /// Read the default PulseAudio output's mute state.
    DefaultAudioSinkMuted,
    /// Read GNOME Mutter's idle counter as Python-compatible digit text.
    IdleMilliseconds,
    /// Read the primary or first active X11 monitor geometry.
    PrimaryGeometry,
}

/// Completed inherited-command output retained alongside its exit status.
#[derive(Debug)]
struct InheritedOutput {
    /// Captured standard output or its read error.
    result: std::io::Result<Vec<u8>>,
    /// Process exit status.
    status: std::process::ExitStatus,
}

/// Run one snapshot command with inherited standard input.
///
/// Parameters: command - command to run; timeout - longest wait.
/// Returns: completed output and status, or an error when it cannot run or times out.
fn output_within_inherited(
    command: &mut Command,
    timeout: Duration,
) -> std::io::Result<InheritedOutput> {
    eprintln!("afk::snapshot_readers::output_within_inherited timeout={timeout:?}");
    let result = run_inherited(command, timeout);
    eprintln!(
        "afk::snapshot_readers::output_within_inherited ok={}",
        result.is_ok()
    );
    result
}

/// Run only the snapshot reader's independent inherited-input path.
///
/// Parameters: command - command to run; timeout - longest wait.
/// Returns: output and status, or an error when it cannot run, reads fail or times out.
fn run_inherited(command: &mut Command, timeout: Duration) -> std::io::Result<InheritedOutput> {
    eprintln!("afk::snapshot_readers::run_inherited timeout={timeout:?}");
    let mut child = command
        .stdin(std::process::Stdio::inherit())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::null())
        .spawn()?;
    let started = std::time::Instant::now();
    let (sender, receiver) = std::sync::mpsc::channel();
    if let Some(mut pipe) = child.stdout.take() {
        std::thread::spawn(move || {
            let mut output = Vec::new();
            let outcome = std::io::Read::read_to_end(&mut pipe, &mut output).map(|_| output);
            let _ = sender.send(outcome);
        });
    }
    let Ok(output) = receiver.recv_timeout(timeout) else {
        child.kill()?;
        child.wait()?;
        return Err(std::io::ErrorKind::TimedOut.into());
    };
    let status = loop {
        if let Some(status) = child.try_wait()? {
            break status;
        }
        if started.elapsed() >= timeout {
            child.kill()?;
            child.wait()?;
            return Err(std::io::ErrorKind::TimedOut.into());
        }
        std::thread::sleep(Duration::from_millis(2));
    };
    eprintln!(
        "afk::snapshot_readers::run_inherited output_bytes={} success={}",
        output.as_ref().map_or(0, Vec::len),
        status.success()
    );
    Ok(InheritedOutput {
        result: output,
        status,
    })
}

/// Answer one snapshot-reader request without exposing command output in logs.
/// Parameters: operation - requested reader and its action.
/// Returns: a native reply, or structured bytes for Python's decoder error.
pub fn answer(operation: Operation) -> Value {
    let action = match &operation {
        Operation::DefaultAudioSinkMuted => "default_audio_sink_muted",
        Operation::IdleMilliseconds => "idle_milliseconds",
        Operation::PrimaryGeometry => "primary_geometry",
    };
    eprintln!("afk::snapshot_readers::answer action={action}");
    let result = match operation {
        Operation::DefaultAudioSinkMuted => default_audio_sink_muted(),
        Operation::IdleMilliseconds => idle_milliseconds(),
        Operation::PrimaryGeometry => primary_geometry(),
    };
    let reply = match result {
        Ok(result) => json!({"result": result, "events": []}),
        Err(error) => json!({"error": error}),
    };
    eprintln!("afk::snapshot_readers::answer replied=true");
    reply
}

/// Run one reader and decode its UTF-8 output, defaulting command failures.
/// Parameters: command - reader command; timeout - longest wait in seconds.
/// Returns: decoded output, None for command failure, or original bytes for decode errors.
fn read_output(command: &mut Command, timeout: Duration) -> Result<Option<String>, Value> {
    eprintln!(
        "afk::snapshot_readers::read_output program={:?} timeout={timeout:?}",
        command.get_program()
    );
    match output_within_inherited(command, timeout) {
        Ok(output) => {
            let success = output.status.success();
            let bytes = match output.result {
                Ok(bytes) => bytes,
                Err(error) => {
                    eprintln!(
                        "afk::snapshot_readers::read_output command_error kind={:?}",
                        error.kind()
                    );
                    return Ok(None);
                }
            };
            match String::from_utf8(bytes) {
                Ok(text) if success => {
                    eprintln!(
                        "afk::snapshot_readers::read_output characters={}",
                        text.chars().count()
                    );
                    Ok(Some(text))
                }
                Ok(_) => {
                    eprintln!("afk::snapshot_readers::read_output command_error nonzero=true");
                    Ok(None)
                }
                Err(error) => {
                    let bytes = error.into_bytes();
                    eprintln!(
                        "afk::snapshot_readers::read_output decode_error bytes={}",
                        bytes.len()
                    );
                    Err(json!({"kind": "decode", "encoding": "utf-8", "bytes": bytes}))
                }
            }
        }
        Err(error) => {
            eprintln!(
                "afk::snapshot_readers::read_output command_error kind={:?}",
                error.kind()
            );
            Ok(None)
        }
    }
}

/// Read whether the default audio output is muted.
/// Parameters: none.
/// Returns: True only for Python-stripped `Mute: yes` output.
fn default_audio_sink_muted() -> Result<Value, Value> {
    eprintln!("afk::snapshot_readers::default_audio_sink_muted parameters=none");
    let mut command = Command::new("env");
    command.args(["LC_ALL=C", "pactl", "get-sink-mute", "@DEFAULT_SINK@"]);
    let output = read_output(&mut command, Duration::from_secs(1))?;
    let result = output.is_some_and(|text| pytext::strip(&text) == "Mute: yes");
    eprintln!("afk::snapshot_readers::default_audio_sink_muted result={result}");
    Ok(json!(result))
}

/// Read GNOME's idle counter while leaving integer conversion to Python.
/// Parameters: none.
/// Returns: captured Unicode digit text, or None for failure or malformed output.
fn idle_milliseconds() -> Result<Value, Value> {
    eprintln!("afk::snapshot_readers::idle_milliseconds parameters=none");
    let mut command = Command::new("gdbus");
    command.args([
        "call",
        "--session",
        "--dest",
        "org.gnome.Mutter.IdleMonitor",
        "--object-path",
        "/org/gnome/Mutter/IdleMonitor/Core",
        "--method",
        "org.gnome.Mutter.IdleMonitor.GetIdletime",
    ]);
    let Some(text) = read_output(&mut command, Duration::from_secs(2))? else {
        eprintln!("afk::snapshot_readers::idle_milliseconds result=None");
        return Ok(Value::Null);
    };
    let expression =
        regex::Regex::new(r"\A\(uint64 (\d+),\)[\s\x1c-\x1f]*\z").expect("valid idle regex");
    let result = expression
        .captures(&text)
        .map(|captures| captures[1].to_owned());
    eprintln!(
        "afk::snapshot_readers::idle_milliseconds present={}",
        result.is_some()
    );
    Ok(json!(result))
}

/// Read primary-first X11 geometry with the original active-monitor fallback.
/// Parameters: none.
/// Returns: the first matching geometry capture, or None for failure or no match.
fn primary_geometry() -> Result<Value, Value> {
    eprintln!("afk::snapshot_readers::primary_geometry parameters=none");
    let mut command = Command::new("xrandr");
    command.arg("--current");
    let Some(text) = read_output(&mut command, Duration::from_secs(2))? else {
        eprintln!("afk::snapshot_readers::primary_geometry result=None");
        return Ok(Value::Null);
    };
    let primary =
        regex::Regex::new(r"(?m)^[^\s\x1c-\x1f]+ connected primary (\d+x\d+[+-]\d+[+-]\d+)")
            .expect("valid primary geometry regex");
    let fallback = regex::Regex::new(r"(?m)^[^\s\x1c-\x1f]+ connected (\d+x\d+[+-]\d+[+-]\d+)")
        .expect("valid fallback geometry regex");
    let result = primary
        .captures(&text)
        .or_else(|| fallback.captures(&text))
        .map(|captures| captures[1].to_owned());
    eprintln!(
        "afk::snapshot_readers::primary_geometry present={}",
        result.is_some()
    );
    Ok(json!(result))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Peer the original process caller with the snapshot's independent runner.
    ///
    /// Parameters: none.
    /// Returns: None.
    #[test]
    fn inherited_reader_has_an_unchanged_old_caller_peer() {
        eprintln!("parameters=none");
        let old = |script: &str| {
            crate::process::output_within(
                Command::new("sh").args(["-c", script]),
                Duration::from_millis(500),
            )
        };
        assert_eq!(old("printf peer").unwrap(), b"peer");
        assert!(old("printf failure; exit 7").is_err());
        assert_eq!(
            old("exec sleep 30").unwrap_err().kind(),
            std::io::ErrorKind::TimedOut
        );
        let inherited = output_within_inherited(
            Command::new("sh").args(["-c", "printf status; exit 7"]),
            Duration::from_millis(500),
        )
        .unwrap();
        assert!(!inherited.status.success());
        assert_eq!(inherited.result.unwrap(), b"status");
        assert_eq!(
            output_within_inherited(
                Command::new("sh").args(["-c", "exec sleep 30"]),
                Duration::from_millis(500),
            )
            .unwrap_err()
            .kind(),
            std::io::ErrorKind::TimedOut
        );
        eprintln!("None");
    }
}
