#!/usr/bin/env python3
"""Bridge native Antigravity status updates to ACC turn and usage tracking."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import UUID, uuid4

ACTIVE = {"working", "tool_use"}
OPEN = ACTIVE | {"reviewing"}


def parse_status(payload):
    """Select the telemetry fields ACC consumes from native status JSON.

    Parameters: payload - decoded provider status object.
    Returns: conversation UUID and sanitized status row, or None before a conversation.
    """
    print(f"payload_is_object={isinstance(payload, dict)}", file=sys.stderr)
    try:
        conversation = str(UUID(payload["conversation_id"]))
    except (ValueError, KeyError, TypeError, AttributeError):
        print(None, file=sys.stderr)
        return None
    context = payload.get("context_window") or {}
    counts = [context.get(key) for key in ("total_input_tokens", "total_output_tokens")]
    total = sum(counts) if all(type(count) is int and count >= 0 for count in counts) else None
    state = "reviewing" if payload.get("tool_confirmation_pending") else payload.get("agent_state")
    row = {"at": time.time(), "state": state, "total": total, "cwd": payload.get("cwd", "")}
    print((conversation, row), file=sys.stderr)
    return conversation, row


def publish_status(root, conversation, row, token, tracker):
    """Record changed samples and forward turn transitions for this ACC launch.

    Parameters: root - tracker state root; conversation - native UUID; row - parsed sample;
        token - ACC launch token; tracker - tracker executable.
    Returns: None after processing the sample.
    """
    print(f"root={root} conversation={conversation} row={row} token={token} tracker={tracker}", file=sys.stderr)
    directory = root / "antigravity"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{conversation}.jsonl"
    row["launch"] = token
    with os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND, 0o600), "a+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(0, size - 8192))
        tail = stream.readlines()
        previous = json.loads(tail[-1]) if tail else {}
        same_launch = previous.get("launch") == token
        if same_launch and all(previous.get(key) == row[key] for key in ("state", "total", "cwd")):
            print(None, file=sys.stderr)
            return
        turn = previous.get("turn", "") if same_launch else ""
        event = []
        if row["state"] in OPEN and not turn:
            turn = uuid4().hex
            event = ["turn-start"]
        elif row["state"] in {"idle", "error"} and turn:
            event = ["turn-complete", "--status", str(int(row["state"] == "error"))]
        row["turn"] = "" if event and event[0] == "turn-complete" else turn
        stream.write((json.dumps(row, separators=(",", ":")) + "\n").encode())
        stream.flush()
    if event:
        subprocess.run(
            [str(tracker), *event, "--token", token, "--turn-id", turn],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=3, check=False,
        )
    print(None, file=sys.stderr)


def main():
    """Read one status payload from Antigravity's session-local status command.

    Parameters: none.
    Returns: zero so the built-in status line remains available.
    """
    print("parameters=none", file=sys.stderr)
    try:
        parsed = parse_status(json.load(sys.stdin))
        token = os.environ.get("CODEX_AGENT_RUN_ID")
        if parsed and token:
            home = Path.home()
            state = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", home / ".local/state/codex-agent-tracker"))
            publish_status(state, *parsed, token, home / ".local/bin/codex-agent-tracker")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(type(error).__name__, file=sys.stderr)
    print(0, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
