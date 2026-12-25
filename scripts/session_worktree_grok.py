"""scripts/session_worktree.py — grok slice.
"""
from __future__ import annotations


import os
import re
import sys
from pathlib import Path


def _grok_sessions_root(grok_home: str = "") -> Path:
    """Return the Grok ``sessions`` directory under ``GROK_HOME``."""
    home = Path(grok_home or os.environ.get("GROK_HOME") or Path.home() / ".grok").expanduser()
    return home / "sessions"


def grok_recovery_turn_state(session_id: str, grok_home: str, requested_ns: int, boot_ns: int) -> tuple[str, int]:
    """Read the latest pre-boot turn of the exact Grok conversation.

    Parameters: session_id - native conversation id; grok_home - saved runtime home;
        requested_ns - ACC turn receipt time; boot_ns - current boot time.
    Returns: open, shutdown, interrupted or empty state, plus the end epoch in
        nanoseconds when interrupted and zero otherwise.
    """
    print(f"session_id={session_id} grok_home={grok_home} requested_ns={requested_ns} "
          f"boot_ns={boot_ns}", file=sys.stderr)
    from acc_runtime_history import timed_records, timestamp

    result = ("", 0)
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", session_id):
        print(result, file=sys.stderr)
        return result
    try:
        files = list(_grok_sessions_root(grok_home).glob(f"*/{session_id}/events.jsonl"))
        if len(files) != 1:
            print(result, file=sys.stderr)
            return result
        markers = (b'"turn_started"', b'"turn_ended"', b'"phase_changed"')
        started = None
        ended = {}
        waiting = False
        for record in timed_records(files[0], markers):
            event = record.get("type")
            if event == "turn_started":
                started = timestamp(record.get("ts")) if record.get("session_id") == session_id else None
                ended = {}
                waiting = False
            elif started is not None and not ended:
                if event == "phase_changed":
                    waiting = record.get("phase") == "permission_prompt"
                elif event == "turn_ended":
                    ended = record
    except OSError:
        print(result, file=sys.stderr)
        return result
    if started is not None and started * 1_000_000_000 < boot_ns and not waiting:
        if not ended:
            result = ("open", 0)
        else:
            ended_at = timestamp(ended.get("ts"))
            cancellation = ended.get("cancellation_context")
            if (ended_at is not None and started <= ended_at
                    and requested_ns <= ended_at * 1_000_000_000 < boot_ns):
                if (ended.get("outcome") == "cancelled" and isinstance(cancellation, dict)
                        and cancellation.get("trigger") == "shutdown"):
                    result = ("shutdown", 0)
                elif ended.get("outcome") == "interrupted":
                    result = ("interrupted", int(ended_at * 1_000_000_000))
    print(result, file=sys.stderr)
    return result
