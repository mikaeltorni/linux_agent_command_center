"""codex-agent-tracker — rate-limit probe spawning.
"""
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import secrets
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


def _rate_limit_probe_argv() -> list[str]:
    """Build the shared ``ca`` argv used by one Codex rate-limit probe."""
    return [
        _tracker_executable_path(),
        "ca",
        "-ng",
        "-nn",
        "-6",
        "-l",
        RATE_LIMIT_PROBE_PROMPT,
    ]


def _rate_limit_probe_tmux_name(instance_id: int) -> str:
    """Return a unique, narrowly scoped tmux name for one probe."""
    return f"{RATE_LIMIT_PROBE_TMUX_PREFIX}{instance_id}-{secrets.token_hex(6)}"


def _prepare_rate_limit_probe_home(instance_id: int) -> Path | None:
    """Create an isolated Codex home linked only to the selected login file.

    Parameters: instance_id - registered Codex account id.
    Returns: private home path, or None when file-based login is unavailable.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    try:
        account = resolve_instance(instance_id)
        auth = Path(account["home"]).expanduser() / "auth.json"
        if not auth.is_file():
            print(None, file=sys.stderr)
            return None
        private = Path(tempfile.mkdtemp(prefix="acc-codex-home-"))
        try:
            (private / "auth.json").symlink_to(auth.resolve())
            (private / "probe-instructions.txt").write_text("No tools.", encoding="utf-8")
        except OSError:
            shutil.rmtree(private, ignore_errors=True)
            raise
    except (OSError, KeyError, CodexInstanceError) as exc:
        append_log(f"rate-limit probe home unavailable instance={instance_id} error={exc}")
        print(None, file=sys.stderr)
        return None
    print(private, file=sys.stderr)
    return private


def _spawn_rate_limit_probe(instance_id: int, project_path: str) -> bool:
    """Start a quiet Codex probe with a private account home and cleanup.

    Thin wrapper delegating to __spawn_rate_limit_probe_impl.
    Parameters: instance_id, project_path.
    Returns: the __spawn_rate_limit_probe_impl result.
    """
    print(f"instance_id={instance_id}, project_path={project_path}", file=sys.stderr)
    _result = __spawn_rate_limit_probe_impl(instance_id, project_path)
    print(_result, file=sys.stderr)
    return _result

def __spawn_rate_limit_probe_impl(instance_id: int, project_path: str) -> bool:
    """Start a quiet Codex probe with a private account home and cleanup.

    Parameters: instance_id - registered account id; project_path - working directory.
    Returns: True when the tmux probe and cleanup were started.
    """
    print(f"instance_id={instance_id} project_path={project_path}", file=sys.stderr)
    if not shutil.which("tmux"):
        append_log(f"rate-limit probe skipped instance={instance_id} reason=tmux-missing")
        print(False, file=sys.stderr)
        return False
    private_home = _prepare_rate_limit_probe_home(instance_id)
    if private_home is None:
        print(False, file=sys.stderr)
        return False
    tmux_name = _rate_limit_probe_tmux_name(instance_id)
    inner_argv = [
        "env",
        f"{ACC_CODEX_INSTANCE_ENV}={instance_id}",
        f"{RATE_LIMIT_PROBE_ENV}=1",
        f"ACC_RATE_LIMIT_CODEX_HOME={private_home}",
        "ACC_SESSION_RUN=1",
        "ACC_SKIP_TRACKER=1",
        "ATTS_SUPPRESS_ANNOUNCEMENTS=1",
        *_rate_limit_probe_argv(),
    ]
    try:
        status = create_tmux_agent_session(
            tmux_name,
            project_path,
            inner_argv,
            quiet=True,
        )
    except OSError as exc:
        append_log(
            f"rate-limit probe tmux creation failed instance={instance_id} "
            f"error={exc}"
        )
        shutil.rmtree(private_home, ignore_errors=True)
        print(False, file=sys.stderr)
        return False
    if status != 0:
        append_log(
            f"rate-limit probe tmux creation failed instance={instance_id} "
            f"tmux={tmux_name} status={status}"
        )
        shutil.rmtree(private_home, ignore_errors=True)
        print(False, file=sys.stderr)
        return False
    cleanup = (
        f"sleep {RATE_LIMIT_PROBE_DURATION_SECONDS}; "
        f"tmux kill-session -t {shlex.quote(tmux_name)}; "
        f"rm -rf -- {shlex.quote(str(private_home))}"
    )
    try:
        result = subprocess.run(
            ["tmux", "run-shell", "-b", cleanup],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        append_log(
            f"rate-limit probe cleanup schedule failed instance={instance_id} "
            f"tmux={tmux_name} error={exc}"
        )
        _close_rate_limit_probe_session(instance_id, tmux_name)
        shutil.rmtree(private_home, ignore_errors=True)
        print(False, file=sys.stderr)
        return False
    if result.returncode != 0:
        append_log(
            f"rate-limit probe cleanup schedule failed instance={instance_id} "
            f"tmux={tmux_name} status={result.returncode}"
        )
        _close_rate_limit_probe_session(instance_id, tmux_name)
        shutil.rmtree(private_home, ignore_errors=True)
        print(False, file=sys.stderr)
        return False
    append_log(
        f"rate-limit probe spawned instance={instance_id} tmux={tmux_name} "
        f"model={RATE_LIMIT_PROBE_MODEL} cleanup_seconds={RATE_LIMIT_PROBE_DURATION_SECONDS}"
    )
    print(True, file=sys.stderr)
    return True


def _close_rate_limit_probe_session(instance_id: int, tmux_name: str) -> None:
    """Best-effort close a probe immediately if delayed cleanup cannot start."""
    try:
        result = subprocess.run(
            ["tmux", "kill-session", "-t", tmux_name],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        append_log(
            f"rate-limit probe emergency cleanup failed instance={instance_id} "
            f"tmux={tmux_name} error={exc}"
        )
        return
    if result.returncode != 0:
        append_log(
            f"rate-limit probe emergency cleanup failed instance={instance_id} "
            f"tmux={tmux_name} status={result.returncode}"
        )


def _refresh_configured_rate_limits() -> bool:
    """Read current usage metadata without waiting for console slash commands.

    Parameters: none.
    Returns: whether the shared status poller completed successfully.
    """
    print("parameters=none", file=sys.stderr)
    poller = shutil.which("agentic-cli-status")
    if not poller:
        append_log("rate-limit all-harness poll refresh failed reason=poller-missing")
        print(False, file=sys.stderr)
        return False
    append_log(f"rate-limit all-harness poll refresh started command={poller} --once --no-tmux-refresh")
    try:
        result = subprocess.run(
            [poller, "--once", "--no-tmux-refresh"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        append_log(f"rate-limit all-harness poll refresh failed error={exc}")
        print(False, file=sys.stderr)
        return False
    succeeded = result.returncode == 0
    append_log(
        "rate-limit all-harness poll refresh "
        f"{'complete' if succeeded else 'failed'} status={result.returncode}"
    )
    print(succeeded, file=sys.stderr)
    return succeeded


def _validated_codex_window(window, authoritative: bool) -> tuple | None:
    """Accept a supported window with finite, in-range usage and reset values.

    Parameters: window - parsed poller window; authoritative - whether an explicit null reset is meaningful.
    Returns: duration, used percentage and reset timestamp, or None.
    """
    print(f"window={window} authoritative={authoritative}", file=sys.stderr)
    result = None
    if isinstance(window, dict):
        duration = {"5h": 18000, "week": 604800}.get(window.get("label"))
        used = window.get("used_percent")
        reset = window.get("resets_at")
        valid_reset = (isinstance(reset, (int, float)) and not isinstance(reset, bool)
                       and math.isfinite(reset) and reset > 0)
        explicit_idle = authoritative and "resets_at" in window and reset is None and used == 0
        if (duration and isinstance(used, (int, float)) and not isinstance(used, bool)
                and math.isfinite(used) and 0 <= used <= 100 and (valid_reset or explicit_idle)):
            result = (duration, float(used), float(reset) if valid_reset else None)
    print(result, file=sys.stderr)
    return result


def _valid_codex_observation(entry, account: dict, now: float) -> bool:
    """Accept an account-matched and sufficiently fresh status observation.

    Parameters: entry - observed account data; account - registered account; now - current epoch seconds.
    Returns: True when the observation can support a probe decision.
    """
    print(f"entry={entry} account={account} now={now}", file=sys.stderr)
    result = False
    if isinstance(entry, dict) and not entry.get("error") and not entry.get("stale"):
        expected_home, observed_home = account.get("home"), entry.get("home")
        observed = entry.get("observed_at")
        result = bool(
            not (expected_home and observed_home and expected_home != observed_home)
            and isinstance(observed, (int, float)) and not isinstance(observed, bool)
            and math.isfinite(observed) and 0 <= now - observed <= 300
        )
    print(result, file=sys.stderr)
    return result


def _codex_probe_window(window, observed_at: float, now: float, authoritative: bool) -> tuple[str, float | None]:
    """Classify one observed Codex reset as rolling, idle, ambiguous or unknown.

    Parameters: window - parsed status window; observed_at - reading timestamp; now - current epoch seconds; authoritative - whether the reading comes from account metadata.
    Returns: classification and reset timestamp when available.
    """
    print(f"window={window} observed_at={observed_at} now={now} authoritative={authoritative}", file=sys.stderr)
    result = ("unknown", None)
    accepted = _validated_codex_window(window, authoritative)
    if accepted is not None:
        duration, used, reset = accepted
        if reset is None:
            result = ("idle", None)
        elif reset <= observed_at:
            # Account metadata collected after the reset may still report
            # usage from the ended window. Rounded pane readings cannot
            # establish a rollover with nonzero usage on their own.
            result = ("idle", reset)
        elif reset <= now or reset - observed_at > duration + 180:
            result = ("unknown", reset)
        elif used > 0:
            result = ("rolling", reset)
        else:
            result = ("observe", reset)
    print(result, file=sys.stderr)
    return result


def _codex_window_readings(entry, account, now, authoritative):
    """Classify a single matched observation without mixing timestamps.
    Parameters: entry - poller reading; account - registration; now - epoch seconds;
        authoritative - precise metadata.
    Returns: window labels mapped to state, reset, timestamp and source.
    """
    print(f"entry={entry} account={account} now={now} authoritative={authoritative}", file=sys.stderr)
    result = {}
    if (not authoritative or entry.get("home")) and _valid_codex_observation(entry, account, now):
        observed = float(entry["observed_at"])
        windows = entry.get("windows")
        if isinstance(windows, list):
            for window in windows:
                if isinstance(window, dict) and window.get("label") in ("5h", "week"):
                    state, reset = _codex_probe_window(window, observed, now, authoritative)
                    label = window["label"]
                    result[label] = (("unknown", None, observed, entry.get("source"))
                                     if label in result else (state, reset, observed, entry.get("source")))
    print(result, file=sys.stderr)
    return result


def _codex_probe_sample(status, account: dict, now: float) -> dict:
    """Extract this registered account's independent current window states.

    Parameters: status - shared poller document; account - registered Codex account; now - current epoch seconds.
    Returns: per-window classification, reset and observation time, or an empty dict.
    """
    print(f"status={status} account={account} now={now}", file=sys.stderr)
    clis = status.get("clis") if isinstance(status, dict) else None
    codex = clis.get("codex") if isinstance(clis, dict) else None
    codex = codex if isinstance(codex, dict) else {}
    rows = codex.get("instances")
    if isinstance(rows, list):
        matches = [row for row in rows if isinstance(row, dict) and str(row.get("id")) == str(account.get("id"))]
        entry = matches[0] if len(matches) == 1 else None
    else:
        entry = codex if str(codex.get("selected", 1)) == str(account.get("id")) else None
    if isinstance(entry, dict) and "timer_windows" in entry:
        timer = {"home": entry.get("timer_home"), "observed_at": entry.get("timer_observed_at"),
                 "windows": entry.get("timer_windows"), "source": "codex_metadata"}
        result = _codex_window_readings(timer, account, now, True)
        # A newer usage sample can rule out a probe, never authorize one.
        if result:
            latest = _codex_window_readings(entry, account, now, False)
            for label, reading in latest.items():
                if label in result and reading[0] == "rolling" and reading[2] > result[label][2]:
                    result[label] = reading
    else:
        result = _codex_window_readings(entry, account, now, False)
    print(result, file=sys.stderr)
    return result


def _codex_observed_window_state(first: tuple, second: tuple) -> str:
    """Resolve an ambiguous full window from two independent observations.

    Parameters: first - original classification and timestamps; second - later classification and timestamps.
    Returns: rolling, idle or unknown.
    """
    print(f"first={first} second={second}", file=sys.stderr)
    result = "unknown"
    if second[0] in ("rolling", "idle"):
        result = second[0]
    elif first[1] is not None and second[1] is not None and first[3] == second[3] and second[0] == "observe":
        elapsed = second[2] - first[2]
        drift = second[1] - first[1]
        # Precise metadata can distinguish a sliding timestamp after one
        # five-second follow-up. Leave fixed and rounded clocks conservative.
        if first[3] == "codex_metadata" and first[0] == "observe" and elapsed >= 5 and drift >= 3 and abs(drift - elapsed) <= 2:
            result = "idle"
        elif first[3] == "codex_metadata" and elapsed >= 45:
            if abs(drift) <= 5:
                result = "rolling"
            elif drift >= 30 and abs(drift - elapsed) <= 20:
                result = "idle"
        elif first[3] != "codex_metadata" and elapsed >= 180:
            if abs(drift) <= 60:
                result = "rolling"
            elif drift >= 120 and abs(drift - elapsed) <= 65:
                result = "idle"
    print(result, file=sys.stderr)
    return result


def _wait_for_rate_limit_observations(seconds: float = 190) -> tuple[dict, float]:
    """Wait for a second read-only observation of ambiguous full windows.

    Parameters: seconds - delay before the next observation.
    Returns: refreshed status document and its current epoch time.
    """
    print(f"seconds={seconds}", file=sys.stderr)
    print(f"Checking full Codex reset windows before starting probes ({seconds:g} seconds).", file=sys.stderr)
    time.sleep(seconds)
    _refresh_configured_rate_limits()
    result = (read_rate_limit_status(), time.time())
    print(result, file=sys.stderr)
    return result


def _run_codex_probe_decision(instance_id: int, states: dict, project_path: str) -> str:
    """Act on one account's verified window states.

    Parameters: instance_id - registered account id; states - window classifications; project_path - project used for the probe.
    Returns: started, skipped, pending or failed.
    """
    print(f"instance_id={instance_id} states={states} project_path={project_path}", file=sys.stderr)
    if "idle" in states.values():
        result = "started" if _spawn_rate_limit_probe(instance_id, project_path) else "failed"
    elif all(states[label] == "rolling" for label in ("5h", "week")):
        append_log(f"rate-limit probe skipped instance={instance_id} reason=both-windows-rolling")
        result = "skipped"
    elif all(value in ("rolling", "observe") for value in states.values()):
        result = "pending"
    else:
        append_log(f"rate-limit probe deferred instance={instance_id} reason=unverified-windows")
        print(f"Codex instance {instance_id}: rate-limit windows unavailable; probe deferred.", file=sys.stderr)
        result = "failed"
    print(result, file=sys.stderr)
    return result


def _start_registered_codex_probes(project_path: str) -> bool:
    """Probe registered Codex accounts unless both windows are already rolling.

    Parameters: project_path - Git checkout used by each isolated probe pane.
    Returns: whether all required account probes started successfully.
    """
    print(f"project_path={project_path}", file=sys.stderr)
    rows = list_instances()
    status = read_rate_limit_status()
    now = time.time()
    restricted = codex_weekly_restrictions(status, now=now)
    required = ("5h", "week")
    results = []
    pending = []
    for row in rows:
        try:
            instance_id = int(row.get("id"))
        except (TypeError, ValueError, AttributeError):
            append_log(f"rate-limit probe skipped malformed instance row={row!r}")
            results.append("failed")
            continue
        if instance_id <= 0:
            append_log(f"rate-limit probe skipped invalid instance={instance_id}")
            results.append("failed")
            continue
        if instance_id in restricted:
            results.append("skipped")
            continue
        sample = _codex_probe_sample(status, row, now)
        states = {label: sample.get(label, ("unknown",))[0] for label in required}
        decision = _run_codex_probe_decision(instance_id, states, project_path)
        if decision == "pending":
            pending.append((row, instance_id, sample, states))
        else:
            results.append(decision)
    precise = [item for item in pending if all(
        item[2][label][3] == "codex_metadata" for label in required if item[3][label] == "observe")]
    rounded = [item for item in pending if item not in precise]
    for delay, group in ((50, precise), (140 if precise else 190, rounded)):
        if not group:
            continue
        later_status, later_now = _wait_for_rate_limit_observations(delay)
        for row, instance_id, sample, states in group:
            later = _codex_probe_sample(later_status, row, later_now)
            for label in required:
                if states[label] == "observe":
                    states[label] = _codex_observed_window_state(
                        sample[label], later.get(label, ("unknown", None, later_now, None)))
            decision = _run_codex_probe_decision(instance_id, states, project_path)
            results.append("failed" if decision == "pending" else decision)
    append_log(
        f"rate-limit probe launch complete requested={len(rows)} "
        f"started={results.count('started')} skipped={results.count('skipped')} "
        f"failed={results.count('failed')}"
    )
    succeeded = len(results) == len(rows) and "failed" not in results
    print(succeeded, file=sys.stderr)
    return succeeded
