#!/usr/bin/env python3
"""Tests for Agent Command Center tracker runtime helpers.

Components:
  - load_tracker_module(): Imports the executable tracker script as a module.
  - test_agent_metadata_env_uses_codex_agent_display(): Verifies command labels.
  - test_prompt_from_args_preserves_parentheses(): Verifies shell-safe prompt text.

These tests exercise pure helper behavior only; they do not launch agents or
touch the user's installed tracker state.
"""

from __future__ import annotations

import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


def load_tracker_module():
    """Import the executable tracker script for direct helper testing.

    Returns:
        Loaded Python module object for scripts/codex-agent-tracker.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_runtime", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_runtime", loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_agent_metadata_env_uses_codex_agent_display(monkeypatch):
    """Codex runtime launches should announce as Codex Agent by default."""
    monkeypatch.setenv("CODEX_TTS_VOICE", "af_test")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env(
        "codex",
        "/repo",
        2,
        "Example Project",
        3,
    )

    assert env["CODEX_AGENT_DISPLAY"] == "Codex Agent"
    assert env["CODEX_AGENT_LABEL"] == "Example Project instance 3"
    assert env["CODEX__TTS_VOICE"] == "af_test"


def test_prompt_from_args_preserves_parentheses(monkeypatch):
    """Prompt parsing should preserve parentheses passed as command arguments."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")

    prompt = tracker.prompt_from_args_or_stdin(["fix", "ca", "(keep", "this)"])

    assert prompt == "fix ca (keep this)"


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
