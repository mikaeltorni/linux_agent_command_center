"""Collect CLI token rates in a child process of the monitor.

Scanning token histories is constant work. Inside the monitor it held the
interpreter lock and made each taskbar update several times slower. The native
child writes one JSON line of rate rows per scan, and ends when its standard
input closes, which happens when the monitor stops, crashes or re-executes itself.
"""
from __future__ import annotations

import json
import os
import select
import subprocess
import threading
from typing import Any

from acc_token_usage import rates_program

STOP_POLL_SECONDS = 0.1


def relay_rates(stop: threading.Event, rate_state: dict[str, Any]) -> None:
    """Copy rows from one worker process into the shared rate state.

    Parameters: stop - monitor shutdown event; rate_state - atomic latest rate rows.
    Returns: None once stopped or when the worker ends.
    """
    print(f"stop={stop} rate_state_rows={len(rate_state.get('rows') or [])}")
    worker = subprocess.Popen(
        [str(rates_program())],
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
