"""Antigravity follow-up timing through native hooks and Kitty title bars."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from agent_status_publisher import build_agent_status_entries
from antigravity_status import read_launch_status
from rust_tools import tool_path


def test_followup_published_while_previous_finish_waits(tmp_path):
    """Expose the next native start before a slow finish reaches the tracker.

    Parameters: tmp_path - isolated tracker home, journal and dispatch gate.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    bridge = tool_path("acc-antigravity-hook")
    env = dict(HOME=str(tmp_path), PATH=os.defpath, ACC_ANTIGRAVITY_RUN_ID="native",
               ACC_TRACKER_STATE_DIR=str(tmp_path))
    tracker = tmp_path / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.write_text('#!/bin/sh\nif [ "$1" = turn-complete ]; then flock "$HOME/gate" true; fi\n'
                       'echo "$1" >> "$HOME/events"\n')
    tracker.chmod(0o700)
    conversation = str(uuid4())
    events = tmp_path / "events"
    with (tmp_path / "gate").open("a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        for index, event in enumerate(("PreInvocation", "Stop", "PreInvocation")):
            payload = dict(hookEventName=event, conversationId=conversation, cwd="/repo")
            reply = subprocess.run([bridge, "--hook"], env=env, input=json.dumps(payload),
                                   text=True, capture_output=True, check=True, timeout=6 if index == 1 else 2)
            assert reply.stdout.strip() == "{}", event
            sample = read_launch_status(tmp_path, "native")
            assert sample["state"] == ("idle" if event == "Stop" else "working"), event
            if index == 0:
                first = sample["started_at"]
        assert sample["started_at"] > first
        agent = dict(token="native", kind="antigravity", feature_key="test", active_turn=False)
        session = dict(tmux_name="acc-antigravity-active", kind="antigravity",
                       launch_env={"ACC_FEATURE_KEY": "test"})
        row, = build_agent_status_entries(
            {"agents": {"native": agent}}, [session], state_dir=tmp_path, activity_state={},
            capture_pane=lambda _: "> follow-up\nRunning command...\nesc to cancel",
            tmux_has_session=lambda _: True, tmux_session_starts=lambda: {}, rate_limit_status={},
        )
        assert row.phase == "RUNNING"
        assert row.run_started_at.isoformat() == sample["started_at"]
        assert events.read_text().splitlines() == ["turn-start"]
    deadline = time.monotonic() + 3
    while len(events.read_text().splitlines()) < 3 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert events.read_text().splitlines() == ["turn-start", "turn-complete", "turn-start"]
    print(None)
