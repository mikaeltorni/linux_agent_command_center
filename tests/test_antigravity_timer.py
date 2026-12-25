"""Antigravity follow-up timing through native hooks and Kitty title bars."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import MagicMock
from uuid import uuid4

from agent_activity_age import RUN_TIMER_RGB, activity_ages_for_entries
from agent_status_publisher import build_agent_status_entries
from antigravity_status import read_launch_status
from kitty_outline import build_frame_age_line
import kitty_outline_helper as helper
from rust_tools import antigravity_sample, tool_path
from test_kitty_outline_common import _host_with_mock_display, _prepare_corner_labels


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


def test_titlebar_follows_native_turns_between_publisher_frames(tmp_path, monkeypatch):
    """Show the live follow-up through a stale draft frame and then its actual end.

    Parameters: tmp_path - per-launch telemetry root; monkeypatch - display and clock isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".local/bin").mkdir(parents=True)
    (tmp_path / ".local/bin/codex-agent-tracker").symlink_to("/bin/true")
    monkeypatch.setattr(helper, "_X11", MagicMock())
    now = 1_700_000_027
    monkeypatch.setattr(time, "time", lambda: now)
    conversation = str(uuid4())
    host, display = _host_with_mock_display()
    display.text_extents.return_value = (120, 14, 11)
    _prepare_corner_labels(host)
    app = object.__new__(helper.OutlineHelperApp)
    app.frames = {}
    app._ages = {}
    draft = dict(kind="antigravity", tmux_name="n1", phase="DRAFT", run_token="active",
                 last_worked_at=now - 27, worktree_unpushed=1, worktree_behind=7)

    def send(row):
        """Pass a published terminal row through the actual AGE protocol.

        Parameters: row - synthetic terminal snapshot with a launch identity.
        Returns: None.
        """
        print(f"row={object.__repr__(row)}")
        banner = activity_ages_for_entries([row])["n1"]
        app._handle_line(build_frame_age_line("n1", banner))
        host.set_age(app._ages["n1"])
        print(None)

    send(draft)
    host.place(0, 0, 800, 600)
    assert host.age._last_text == "↑1 ↓7 · 27s ago"
    original = app._ages["n1"]
    for bad in ("%%% 0", "YQ== invalid"):
        app._handle_line(f"AGE n1 230 194 0 123 run 0 - 0 {bad}")
        assert app._ages["n1"] == original, bad
    for state, elapsed, expected in (("working", 24, "0:24"), ("idle", 2, "2s ago")):
        at = now - elapsed
        payload = dict(hookEventName="PreInvocation" if state == "working" else "Stop",
                       conversationId=conversation, cwd="/repo")
        antigravity_sample(tmp_path, "active", payload, at, hook=True)
        host.place(0, 0, 800, 600)
        assert host.age._last_text == f"↑1 ↓7 · {expected}", state
        if state == "working":
            assert host.age.spec.rgb == RUN_TIMER_RGB
            now += 1
            for changes, text in (
                (dict(run_token="neighbor"), "28s ago"),
                (dict(kind="codex"), "28s ago"),
                (dict(phase="RUNNING", run_active=True, task_started_at=at - 60, run_started_at=at - 60), "0:25"),
                (dict(phase="ATTN", paused_elapsed_seconds=8), "0:08"),
                (dict(phase="RATE", queued_reset_at=now + 90), "-1:30"),
                (dict(phase="RUNNING", run_active=True, task_started_at=at, run_started_at=now - 12), "0:12"),
                ({}, "0:25"),
            ):
                send(dict(draft, **changes))
                host.place(0, 0, 800, 600)
                assert host.age._last_text == f"↑1 ↓7 · {text}", changes
    print(None)
