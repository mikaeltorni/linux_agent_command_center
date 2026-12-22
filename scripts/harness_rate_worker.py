#!/usr/bin/env python3
"""Collect CLI token rates in a child process of the monitor.

Scanning token histories is constant Python work. Inside the monitor it held
the interpreter lock and made each taskbar update several times slower. The
child writes one JSON line of rate rows per scan and exits once its stdin
closes, which happens when the monitor stops, crashes or re-executes itself.
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

SCAN_INTERVAL_SECONDS = 5.0
STOP_POLL_SECONDS = 0.1
WORKER_NICENESS = 10


def relay_rates(stop: threading.Event, rate_state: dict[str, Any]) -> None:
    """Copy rows from one worker process into the shared rate state.

    Parameters: stop - monitor shutdown event; rate_state - atomic latest rate rows.
    Returns: None once stopped or when the worker ends.
    """
    print(f"stop={stop} rate_state_rows={len(rate_state.get('rows') or [])}")
    worker = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve())],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    pending = b""
    try:
        while not stop.is_set():
            if not select.select([worker.stdout], [], [], STOP_POLL_SECONDS)[0]:
                continue
            chunk = os.read(worker.stdout.fileno(), 65536)
            if not chunk:
                break
            *lines, pending = (pending + chunk).split(b"\n")
            if lines:
                rate_state["rows"] = json.loads(lines[-1])
    finally:
        worker.stdin.close()
        worker.terminate()
        worker.wait()
        worker.stdout.close()
    print(None)


def exit_with_parent() -> None:
    """End this process as soon as the monitor's pipe closes.

    Parameters: none.
    Returns: never; the process exits even during a long scan.
    """
    print("parameters=none", file=sys.stderr)
    while os.read(0, 1024):
        pass
    os._exit(0)


def main() -> None:
    """Scan token histories repeatedly and write rows for the monitor.

    Parameters: none.
    Returns: never; exit_with_parent ends the process.
    """
    print("parameters=none", file=sys.stderr)
    rows_out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    # Function traces print to stdout, so keep them out of the row stream.
    os.dup2(2, 1)
    threading.Thread(target=exit_with_parent, name="parent-watch", daemon=True).start()
    os.nice(WORKER_NICENESS)
    from acc_model_status_bar import build_published_harness_rates

    while True:
        try:
            rows = build_published_harness_rates()
            rows_out.write(json.dumps(rows) + "\n")
            rows_out.flush()
        except BrokenPipeError:
            os._exit(0)
        except Exception as exc:  # best-effort display data
            print(f"harness rate collection unavailable: {exc}", file=sys.stderr)
        time.sleep(SCAN_INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
