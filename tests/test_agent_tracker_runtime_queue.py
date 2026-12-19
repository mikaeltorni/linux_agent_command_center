"""test_agent_tracker_runtime checks: queue scenarios (split from tests/test_agent_tracker_runtime.py)."""

from __future__ import annotations
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace
import pytest
from contextlib import redirect_stdout, contextmanager
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tracker_project_context
import tracker_sessions

from test_agent_tracker_runtime_common import (
    ROOT,
    TRACKER_PATH,
    _TtyStdin,
    _capture_agent_tts,
    _patch_qr_direct_launch,
    _silent_args,
    _write_lmstudio_selection,
    load_tracker_module,
)


def test_queue_commands_log_state_transitions(monkeypatch):
    """Manual queue operations should leave observable tracker events."""
    tracker = load_tracker_module()
    logged = []
    state = {
        "agents": {},
        "qwen_queue": [
            {"id": "queued-1", "status": "queued"},
            {"id": "done-1", "status": "done"},
            {"id": "failed-1", "status": "failed"},
        ],
        "settings": {},
    }

    @contextmanager
    def fake_locked_state():
        """Provide mutable queue state for command handlers."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "append_log", logged.append)

    assert tracker.cmd_queue_cancel(type("Args", (), {"id": "queued-1"})()) == 0
    assert tracker.cmd_queue_retry(type("Args", (), {"id": "failed-1"})()) == 0
    assert tracker.cmd_queue_clear_done(type("Args", (), {})()) == 0

    assert any("queue cancel queued-1" in entry for entry in logged)
    assert any("queue retry failed-1" in entry for entry in logged)
    assert any("queue clear done removed=2" in entry for entry in logged)


def test_mark_running_queue_done_logs_orphan_transition(monkeypatch):
    """Automatic queue completion should record the orphaned running item."""
    tracker = load_tracker_module()
    logged = []
    state = {
        "agents": {},
        "qwen_queue": [
            {
                "id": "running-1",
                "status": "running",
                "started_at": "2026-06-10T12:00:00+00:00",
            }
        ],
    }
    monkeypatch.setattr(tracker, "append_log", logged.append)
    monkeypatch.setattr(
        tracker,
        "datetime",
        type(
            "FakeDateTime",
            (),
            {
                "fromisoformat": staticmethod(datetime.fromisoformat),
                "now": staticmethod(lambda tz=None: datetime.fromisoformat("2026-06-10T12:00:30+00:00")),
            },
        ),
    )

    tracker.mark_running_queue_done(state)

    assert state["qwen_queue"][0]["status"] == "done"
    assert any("queue orphan done running-1" in entry for entry in logged)


def test_followup_chain_allows_qwen_interrupt_without_queue_id(monkeypatch):
    """Chained Local follow-ups should be interruptible after the original queue item is done."""
    tracker = load_tracker_module()
    interrupted = []

    monkeypatch.setattr(tracker, "pid_alive", lambda pid: True)
    monkeypatch.setattr(tracker.os, "getpgid", lambda pid: 4242)
    monkeypatch.setattr(tracker.os, "getpgrp", lambda: 100)
    monkeypatch.setattr(tracker.os, "killpg", lambda pgid, signal: interrupted.append((pgid, signal)))
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    tracker.interrupt_qwen_wrapper_after_turn(
        {
            "kind": "qwen",
            "queue_id": "",
            "followup_chain": True,
            "pid": 1234,
            "child_pid": 0,
        },
        "session-task-complete",
    )

    assert interrupted == [(4242, tracker.signal.SIGINT)]


def test_finished_queue_id_does_not_clear_followup_chain():
    """Tracker session updates may clear stale queue ids but must preserve follow-up chaining."""
    tracker = load_tracker_module()
    state = {
        "agents": {
            "token": {
                "token": "token",
                "queue_id": "qa-done",
                "followup_chain": True,
                "active_turn": False,
                "active_turn_id": "",
            }
        },
        "qwen_queue": [{"id": "qa-done", "status": "done"}],
        "session_agent_tokens": {},
    }
    agent = state["agents"]["token"]

    changed = tracker.mark_agent_turn_started(
        state,
        agent,
        Path("/tmp/session.jsonl"),
        {"turn_id": "turn-2", "last_completed_turn_id": ""},
    )

    assert changed is True
    assert agent["queue_id"] == ""
    assert agent["followup_chain"] is True


def test_queued_qwen_turn_preserves_selector_model_env(monkeypatch):
    """Queued qa launches should receive the selector model from the enqueue env."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    @contextmanager
    def fake_locked_state():
        """Provide shared queue state for the enqueue and exec phases."""
        yield state

    def fake_exec(kind, project_path, env, command):
        """Capture the would-be exec payload without replacing the test process."""
        launched.append((kind, project_path, env, command))

    monkeypatch.setenv("CODEX_AGENT_LMSTUDIO_MODEL", "qwen3.8-27b")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(tracker, "exec_agent_command", fake_exec)

    result = tracker.queue_qwen_turn("fix tests")

    assert result == 127
    assert launched
    assert launched[0][2]["CODEX_AGENT_LMSTUDIO_MODEL"] == "qwen3.8-27b"
    assert launched[0][2]["CODEX_AGENT_QUEUE_ID"].startswith("qa-")


def test_queued_qwen_resume_pins_default_project(monkeypatch):
    """A busy Qwen resume must keep the same explicit cwd as a direct qr."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    @contextmanager
    def fake_locked_state():
        """Provide shared queue state for enqueue and handoff."""
        yield state

    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_resume_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(
        tracker, "active_project_instance_number", lambda state, path, kind: 1
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.append(
            (project_path, command)
        ),
    )

    result = tracker.queue_qwen_turn("continue work", resume=True)

    assert result == 127
    assert launched == [
        (
            "/repo",
            [
                tracker.AGENT_TYPES["qwen"]["command"],
                "--cd",
                "/repo",
                "resume",
                "continue work",
            ],
        )
    ]
