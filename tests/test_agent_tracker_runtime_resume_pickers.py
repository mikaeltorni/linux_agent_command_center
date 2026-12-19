"""test_agent_tracker_runtime checks: resume_pickers scenarios (split from tests/test_agent_tracker_runtime.py)."""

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


def test_qr_without_prompt_launches_cwd_resume_picker(monkeypatch):
    """No-argument qr should launch Qwen's cwd-scoped resume picker (no --all)."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    _patch_qr_direct_launch(monkeypatch, tracker, state, launched)

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert launched["kind"] == "qwen"
    assert launched["command"] == [
        tracker.AGENT_TYPES["qwen"]["command"],
        "--cd",
        "/repo",
        "resume",
    ]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qra_without_prompt_launches_resume_all_picker(monkeypatch):
    """No-argument qra should launch Qwen's all-repos resume picker (resume --all)."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    _patch_qr_direct_launch(monkeypatch, tracker, state, launched)

    result = tracker.cmd_resume_qwen(
        type("Args", (), {"prompt": [], "session_id": "", "resume_all": True})()
    )

    assert result == 127
    assert launched["command"] == [
        tracker.AGENT_TYPES["qwen"]["command"],
        "resume",
        "--all",
    ]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_prompt_direct_launch_marks_followup_chain(monkeypatch):
    """Prompted direct qr resumes should also show the next qwen follow-up prompt."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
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
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 2)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: f"enriched: {prompt}")
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"env": env, "command": command}),
    )

    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": ["continue"], "session_id": ""})())

    assert result == 127
    assert launched["command"] == [
        tracker.AGENT_TYPES["qwen"]["command"],
        "--cd",
        "/repo",
        "resume",
            "continue",
    ]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_direct_launch_preserves_prompt_with_native_skill_delivery(monkeypatch, tmp_path):
    """Keep Qwen resume text intact while preserving native skill selections.

    Parameters: monkeypatch - runtime patcher; tmp_path - isolated skill/settings files.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}, tmp_path={tmp_path}')
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    prompts = tmp_path / "programming-prompts"
    source = prompts / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skills" / "logging" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: logging\n---\n# Logging\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        '{"programming_prompts": {"skills": {"v2": {"logging": {"enabled": {"qa": true}}}}}}',
        encoding="utf-8",
    )

    @contextmanager
    def fake_locked_state():
        """Yield private tracker state.
        Parameters: none.
        Returns: the yielded mutable tracker state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(command=command),
    )

    before = settings.read_bytes()
    result = tracker.cmd_resume_qwen(
        type("Args", (), {"prompt": ["continue"], "session_id": ""})()
    )

    assert result == 127
    assert launched['command'][-1] == 'continue'
    assert settings.read_bytes() == before
    print(None)


def test_qr_without_prompt_queues_cwd_picker_when_slot_busy(monkeypatch):
    """No-argument qr should queue a cwd-scoped picker (resume_all False) when busy."""
    tracker = load_tracker_module()
    state = {"agents": {"busy": {"kind": "qwen", "active_turn": True}}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    queued = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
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

    def fake_queue_qwen_turn(
        prompt, resume=False, session_id="", resume_all=False, no_skills=False
    ):
        """Capture the picker queue options without starting a worker."""
        queued.update(
            {
                "prompt": prompt,
                "resume": resume,
                "session_id": session_id,
                "resume_all": resume_all,
                "no_skills": no_skills,
            }
        )
        return 127

    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        fake_queue_qwen_turn,
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert queued == {
        "prompt": "",
        "resume": True,
        "session_id": "",
        "resume_all": False,
        "no_skills": False,
    }


def test_all_repos_resume_commands_dispatch_and_default(monkeypatch):
    """cra/qra carry resume_all=True; clra/ccra route to the all-repos pickers."""
    tracker = load_tracker_module()

    cra = tracker.parse_args(["cra"])
    assert cra.func is tracker.cmd_resume_codex
    assert cra.resume_all is True

    qra = tracker.parse_args(["qra"])
    assert qra.func is tracker.cmd_resume_qwen
    assert qra.resume_all is True

    # The cwd-scoped variants must not carry resume_all.
    assert getattr(tracker.parse_args(["cr"]), "resume_all", False) is False
    assert getattr(tracker.parse_args(["qr"]), "resume_all", False) is False

    assert tracker.parse_args(["clra"]).func is tracker.cmd_resume_cline_all
    assert tracker.parse_args(["ccra"]).func is tracker.cmd_resume_claude_all


def test_codex_resume_all_appends_all_flag(monkeypatch):
    """cra with no prompt should hand launch_agent resume_all=True."""
    tracker = load_tracker_module()
    captured = {}

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "_supergoal_args", lambda args: ("", False))
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update({"kind": kind, "prompt": prompt, **kwargs}) or 127,
    )

    args = tracker.parse_args(["cra"])
    result = tracker.cmd_resume_codex(args)

    assert result == 127
    assert captured["kind"] == "codex"
    assert captured["prompt"] == ""
    assert captured["resume_all"] is True


def test_clr_repo_menu_resumes_selected_session(monkeypatch):
    """clr should present this repo's sessions and resume the chosen one by id."""
    tracker = load_tracker_module()
    captured = {}

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "repo")
    monkeypatch.setattr(
        tracker,
        "cline_project_sessions",
        lambda path: [
            {"sessionId": "sid-new", "prompt": "<user_input mode=\"act\">newest</user_input>", "updatedAt": "2026-06-30T10:00:00Z"},
            {"sessionId": "sid-old", "prompt": "older", "updatedAt": "2026-06-29T10:00:00Z"},
        ],
    )
    # Pick the second row (older session).
    monkeypatch.setattr(tracker, "pick_from_menu", lambda title, rows: rows[1][0])
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update({"kind": kind, **kwargs}) or 127,
    )

    args = tracker.parse_args(["clr"])
    result = tracker.cmd_resume_cline(args)

    assert result == 127
    assert captured["kind"] == "cline"
    assert captured["session_id"] == "sid-old"
    assert captured["resume"] is True


def test_clra_execs_native_cline_history(monkeypatch):
    """clra should exec Cline's native all-workspace history TUI."""
    tracker = load_tracker_module()
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *a, **k: {})
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"kind": kind, "command": command}),
    )

    result = tracker.cmd_resume_cline_all(tracker.parse_args(["clra"]))

    assert result == 127
    assert launched["kind"] == "cline"
    assert launched["command"] == [tracker.AGENT_TYPES["cline"]["command"], "history"]


def test_ccra_cross_project_picker_resumes_in_session_dir(monkeypatch):
    """ccra should launch `claude --resume <id>` from the chosen session's cwd."""
    tracker = load_tracker_module()
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield {}

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(
        tracker,
        "claude_all_sessions",
        lambda: [{"session_id": "abc123", "cwd": "/repo/other", "label": "do a thing", "mtime": 0.0}],
    )
    monkeypatch.setattr(tracker, "pick_from_menu", lambda title, rows: rows[0][0])
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: cwd or "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "other")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *a, **k: {})
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "command": command}
        ),
    )

    result = tracker.cmd_resume_claude_all(tracker.parse_args(["ccra"]))

    assert result == 127
    assert launched["kind"] == "claude"
    assert launched["project_path"] == "/repo/other"
    assert launched["command"] == [tracker.AGENT_TYPES["claude"]["command"], "--resume", "abc123"]
