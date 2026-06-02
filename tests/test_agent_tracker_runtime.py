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
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


class _TtyStdin:
    """Small stdin stub for tests that exercise TTY-only command branches."""

    def isatty(self) -> bool:
        """Return True so tracker command handlers take their interactive path."""
        return True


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


def test_agent_metadata_env_uses_kilo_agent_display_and_voice(monkeypatch):
    """Kilo runtime launches should announce with the configured Kilo voice."""
    monkeypatch.setenv("KILO_TTS_VOICE", "af_kilo")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env(
        "kilo",
        "/repo",
        4,
        "Example Project",
        1,
    )

    assert env["CODEX_AGENT_DISPLAY"] == "Kilo Agent"
    assert env["CODEX_AGENT_LABEL"] == "Example Project instance 1"
    assert env["CODEX__TTS_VOICE"] == "af_kilo"


def test_voice_label_uses_short_runtime_names():
    """TTS labels should announce short runtime names without project or Agent suffixes."""
    tracker = load_tracker_module()

    assert tracker.voice_label("Codex Agent", "Example Project instance 1", "codex") == "codex"
    assert tracker.voice_label("Kilo Agent", "Example Project instance 1", "kilo") == "kilo"
    assert tracker.voice_label("Local", "Example Project instance 1", "qwen") == "Local"


def test_prompt_from_args_preserves_parentheses(monkeypatch):
    """Prompt parsing should preserve parentheses passed as command arguments."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")

    prompt = tracker.prompt_from_args_or_stdin(["fix", "ca", "(keep", "this)"])

    assert prompt == "fix ca (keep this)"


def test_ka_prompt_launches_kilo_run_auto_with_activation(monkeypatch):
    """Prompted ka launches should enrich prompts, activate KA, and run Kilo autonomously."""
    tracker = load_tracker_module()
    launched = {}
    activated = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched: {prompt}")
    monkeypatch.setattr(tracker, "activate_agent_instructions", lambda path, agent: activated.append((path, agent)))
    monkeypatch.setattr(tracker, "launch_agent", lambda kind, prompt, resume=False: launched.update({"kind": kind, "prompt": prompt, "resume": resume}) or 127)

    result = tracker.cmd_launch_kilo(type("Args", (), {"prompt": ["fix", "tests"]})())

    assert result == 127
    assert launched == {"kind": "kilo", "prompt": "enriched: fix tests", "resume": False}
    assert tracker.AGENT_TYPES["kilo"]["args"] == ["run", "--auto"]
    assert activated == [("/repo", "ka")]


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


def test_qr_without_prompt_launches_resume_all_picker(monkeypatch):
    """No-argument qr should launch Qwen's resume picker and preserve follow-up chaining."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    activated = []

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "ensure_project_workspace", lambda path: (3, {"project_name": "Repo"}))
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 2)
    monkeypatch.setattr(tracker, "activate_agent_instructions", lambda path, agent: activated.append((path, agent)))
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "env": env, "command": command}
        ),
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert launched["kind"] == "qwen"
    assert launched["command"] == [tracker.AGENT_TYPES["qwen"]["command"], "resume", "--all"]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"
    assert activated == [("/repo", "qr")]


def test_qr_prompt_direct_launch_marks_followup_chain(monkeypatch):
    """Prompted direct qr resumes should also show the next qwen follow-up prompt."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "ensure_project_workspace", lambda path: (3, {"project_name": "Repo"}))
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 2)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched: {prompt}")
    monkeypatch.setattr(tracker, "activate_agent_instructions", lambda path, agent: None)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"env": env, "command": command}),
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": ["continue"], "session_id": ""})())

    assert result == 127
    assert launched["command"] == [tracker.AGENT_TYPES["qwen"]["command"], "resume", "enriched: continue"]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_without_prompt_queues_resume_all_picker_when_slot_busy(monkeypatch):
    """No-argument qr should keep the picker request when waiting for a Local slot."""
    tracker = load_tracker_module()
    state = {"agents": {"busy": {"kind": "qwen", "active_turn": True}}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    queued = {}

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 1)
    monkeypatch.setattr(tracker, "activate_agent_instructions", lambda path, agent: None)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False, session_id="", resume_all=False: queued.update(
            {"prompt": prompt, "resume": resume, "session_id": session_id, "resume_all": resume_all}
        ) or 127,
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert queued == {"prompt": "", "resume": True, "session_id": "", "resume_all": True}
