"""Token-rate collection must run outside the monitor process."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import acc_model_status_bar as model
import agent_status_publisher as publisher
from rust_tools import tool_path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def wait_for(check, seconds=20.0):
    """Poll until a condition holds.

    Parameters: check - condition callable; seconds - longest wait.
    Returns: the last condition value.
    """
    print(f"check={check} seconds={seconds}")
    deadline = time.monotonic() + seconds
    value = check()
    while not value and time.monotonic() < deadline:
        time.sleep(0.02)
        value = check()
    print(value)
    return value


def worker_pids():
    """List this process's live rate workers.

    Parameters: none.
    Returns: worker process ids.
    """
    print("parameters=none")
    found = subprocess.run(
        ["pgrep", "-P", str(os.getpid()), "-f", "acc-harness-rates"], capture_output=True, text=True
    )
    result = [int(pid) for pid in found.stdout.split()]
    print(result)
    return result


def test_rates_come_from_a_child_that_restarts_and_stops(monkeypatch, tmp_path):
    """The monitor receives rows without scanning, survives a crash and leaves no child.

    Parameters: monkeypatch - isolated environment; tmp_path - empty CLI home and state.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    monkeypatch.setattr("harness_rate_worker.rates_program", lambda: tool_path("acc-harness-rates"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "state"))
    local_calls = []
    monkeypatch.setattr(model, "build_published_harness_rates", lambda: local_calls.append(1) or [])
    monkeypatch.setattr(publisher, "RATE_RETRY_SECONDS", 0.05, raising=False)
    stop, state = threading.Event(), {"rows": []}
    thread = threading.Thread(target=publisher._refresh_harness_rates, args=(stop, state), daemon=True)
    thread.start()
    try:
        assert wait_for(lambda: state["rows"] or local_calls), "no token rates arrived"
        assert local_calls == [], "token history was scanned inside the monitor"
        assert {"claude", "codex"} <= {row["kind"] for row in state["rows"]}
        first = worker_pids()
        assert len(first) == 1
        os.kill(first[0], 9)
        assert wait_for(lambda: [pid for pid in worker_pids() if pid not in first]), "crashed worker not replaced"
        assert state["rows"], "a crash cleared the last known rates"
    finally:
        stop.set()
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert worker_pids() == []
    print(None)


def test_worker_exits_when_the_monitor_disappears(tmp_path):
    """Closing the monitor's pipe ends the worker, as exec and crashes do.

    Parameters: tmp_path - empty CLI home and state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    env = {**os.environ, "HOME": str(tmp_path), "ACC_TRACKER_STATE_DIR": str(tmp_path / "state")}
    worker = subprocess.Popen(
        [tool_path("acc-harness-rates")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
    )
    try:
        assert worker.stdout.readline().startswith(b"["), "worker output must be pure JSON lines"
        worker.stdin.close()
        assert worker.wait(timeout=5) == 0
    finally:
        worker.kill()
        worker.wait()
        worker.stdout.close()
    print(None)
