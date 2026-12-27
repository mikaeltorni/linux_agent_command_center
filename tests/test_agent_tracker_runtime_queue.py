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
from contextlib import redirect_stdout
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
from tracker_test_support import locked_state_stub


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
    """Turn-complete interrupt hook must not send SIGINT to live Local Codex sessions.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    interrupted = []

    monkeypatch.setattr(tracker, "pid_alive", lambda pid: True)
    monkeypatch.setattr(tracker.os, "getpgid", lambda pid: 4242)
    monkeypatch.setattr(tracker.os, "getpgrp", lambda: 100)
    monkeypatch.setattr(tracker.os, "killpg", lambda pgid, signal: interrupted.append((pgid, signal)))
    monkeypatch.setattr(tracker.os, "kill", lambda pid, signal: interrupted.append((pid, signal)))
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

    assert interrupted == []
    print(None)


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
    """Queued qa launches should receive the selector model from the enqueue env.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    def fake_exec(kind, project_path, env, command):
        """Capture the would-be exec payload without replacing the test process.

        Parameters: kind - agent kind; project_path - repo path; env - launch env; command - argv.
        Returns: None.
        """
        print(f"kind={kind} project_path={project_path} env={env} command={command}")
        launched.append((kind, project_path, env, command))
        print(None)

    monkeypatch.setenv("ACC_LMSTUDIO_MODEL", "qwen4-35b-a3b")
    monkeypatch.setenv("ACC_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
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
    assert launched[0][2]["ACC_LMSTUDIO_MODEL"] == "qwen4-35b-a3b"
    assert launched[0][2]["ACC_QUEUE_ID"].startswith("qa-")
    print(None)


@pytest.mark.parametrize(
    ("env_vars", "explicit_model", "expected_model"),
    [
        (
            {
                "ACC_LMSTUDIO_MODEL": "acc-model",
                "QWEN_CODEX_LMSTUDIO_MODEL": "qwen-model",
                "LMLA_MAIN_MODEL": "vibethinker",
            },
            "cli-model",
            "cli-model",
        ),
        (
            {
                "ACC_LMSTUDIO_MODEL": "acc-model",
                "QWEN_CODEX_LMSTUDIO_MODEL": "qwen-model",
                "LMLA_MAIN_MODEL": "vibethinker",
            },
            None,
            "acc-model",
        ),
        (
            {
                "QWEN_CODEX_LMSTUDIO_MODEL": "qwen-model",
                "LMLA_MAIN_MODEL": "vibethinker",
            },
            None,
            "qwen-model",
        ),
        (
            {"LMLA_MAIN_MODEL": "vibethinker"},
            None,
            "vibethinker-1.5b",
        ),
        (
            {"LMLA_MAIN_MODEL": "custom-lmla-model"},
            None,
            "custom-lmla-model",
        ),
        (
            {},
            None,
            "qwen4-35b-a3b",
        ),
    ],
)
def test_queued_qwen_turn_honors_model_env_override_precedence(
    monkeypatch, tmp_path, env_vars, explicit_model, expected_model
):
    """Queued qa turns honor CLI > ACC_LMSTUDIO_MODEL > QWEN_CODEX_LMSTUDIO_MODEL > LMLA_MAIN_MODEL > persisted.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated home root;
        env_vars - model env overrides; explicit_model - optional CLI model arg;
        expected_model - resolved model key forwarded to qwen-local.
    Returns: None.
    """
    print(
        f"monkeypatch={monkeypatch} tmp_path={tmp_path} env_vars={env_vars} "
        f"explicit_model={explicit_model} expected_model={expected_model}"
    )
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    monkeypatch.setattr(tracker.Path, "home", classmethod(lambda cls: tmp_path))
    _write_lmstudio_selection(tmp_path, "qwen4-35b-a3b")
    for var in ("ACC_LMSTUDIO_MODEL", "QWEN_CODEX_LMSTUDIO_MODEL", "LMLA_MAIN_MODEL"):
        monkeypatch.delenv(var, raising=False)
    for var, value in env_vars.items():
        monkeypatch.setenv(var, value)
    monkeypatch.setenv("ACC_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.append((env, list(command))),
    )

    result = tracker.queue_qwen_turn("fix tests", model=explicit_model)

    assert result == 127
    assert len(launched) == 1
    env, command = launched[0]
    assert env["ACC_LMSTUDIO_MODEL"] == expected_model
    assert command[command.index("-m") + 1] == expected_model
    assert command[-1] == "fix tests"
    print(None)


def test_queued_qwen_resume_pins_default_project(monkeypatch):
    """A busy Qwen resume must keep the same explicit cwd as a direct qr.

    Parameters: monkeypatch - pytest monkeypatch fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    for var in ("ACC_LMSTUDIO_MODEL", "QWEN_CODEX_LMSTUDIO_MODEL", "LMLA_MAIN_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(tracker, "persisted_lmstudio_model", lambda: "")
    monkeypatch.setenv("ACC_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_resume_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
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
    print(None)


@pytest.mark.parametrize("reason", ["missing", "cancelled", "older", "busy"])
def test_wait_for_slot_rejects_or_waits(monkeypatch, reason):
    """Reject missing and cancelled jobs, and wait behind earlier jobs or active agents.
    Parameters: monkeypatch - isolated bindings; reason - launch blocker.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} reason={reason}")
    tracker = load_tracker_module()
    item = dict(id="target", status="cancelled" if reason == "cancelled" else "queued", created_at="2")
    jobs = [] if reason == "missing" else [item]
    agents = {}
    if reason == "older":
        jobs.append(dict(id="ahead", status="queued", created_at="1"))
    if reason == "busy":
        agents["active"] = dict(kind="qwen", active_turn=True)
    state = dict(qwen_queue=jobs, agents=agents, settings=dict(qwen_parallelism=1))
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    for name in ("clean_stale_agents", "scan_live_agents", "process_pending_qwen_interrupts",
                 "clean_stale_queue_items", "mark_running_queue_done"):
        monkeypatch.setattr(tracker, name, lambda state: None)
    waits = []
    monkeypatch.setattr(tracker, "time", SimpleNamespace(
        sleep=lambda seconds: (waits.append(seconds), item.update(status="cancelled"))))
    assert tracker.wait_for_qwen_slot_and_exec("target") == 1
    assert waits == ([2] if reason in ("older", "busy") else [])
    assert all("started_at" not in job for job in jobs)
    print(None)
