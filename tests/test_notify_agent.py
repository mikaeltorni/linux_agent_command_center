#!/usr/bin/env python3
"""Tests for notify_agent.py — simulation only, no system changes."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

# Add scripts to path
sys.path.insert(0, str(Path("scripts").resolve()))
from importlib.util import spec_from_file_location, module_from_spec

notify = spec_from_file_location("notify_agent", "./scripts/notify_agent.py")
mod = module_from_spec(notify)
notify.loader.exec_module(mod)


def test_append_line_creates_parent_dirs():
    """append_line should create parent directories and append content."""
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "sub" / "file.log"
        mod.append_line(p, "hello world\n")
        assert p.read_text() == "hello world\n", f"Expected hello world, got {p.read_text()!r}"
        mod.append_line(p, "second line\n")
        assert p.read_text() == "hello world\nsecond line\n"


def test_repository_log_dir_defaults_to_hidden_log_folder():
    """Agent Command Center logs should default to its repository .log folder."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        expected = home / "projects" / "agent_command_center" / ".log"
        assert mod.repository_log_dir(home=home) == expected


def test_main_agent_turn_complete():
    """main() should return 0 for agent-turn-complete type."""
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [sys.executable, "./scripts/notify_agent.py", json.dumps({"type": "agent-turn-complete"})],
            capture_output=True, text=True,
            env={
                **os.environ,
                "CODEX_AGENT_LABEL": "TestAgent",
                "CODEX_AGENT_QUEUE_ID": "",
                "CODEX_HOME": str(Path(td) / ".codex-qwen"),
            },
        )
    assert proc.returncode == 0


def test_notification_label_uses_short_runtime_names():
    """Notify fallback speech should use short runtime names."""
    assert mod.notification_label("Codex Agent", "Example Project instance 1") == "codex"
    assert mod.notification_label("Kilo Agent", "Example Project instance 1") == "kilo"
    assert mod.notification_label("Local", "Example Project instance 1") == "Local"


def test_main_empty_payload_returns_zero():
    """main() should return 0 when called with no arguments."""
    proc = subprocess.run([sys.executable, "./scripts/notify_agent.py"], capture_output=True, text=True)
    assert proc.returncode == 0, f"Expected returncode 0, got {proc.returncode}"


def test_main_non_matching_type_returns_zero():
    """main() should return 0 immediately for non-matching types."""
    proc = subprocess.run(
        [sys.executable, "./scripts/notify_agent.py", json.dumps({"type": "other-event"})],
        capture_output=True, text=True,
    )
    assert proc.returncode == 0


def test_notify_tracker_turn_complete_returns_false_without_queue_id():
    """notify_tracker_turn_complete should return False when queue_id is empty."""
    with tempfile.TemporaryDirectory():
        os.environ["CODEX_AGENT_QUEUE_ID"] = ""
        os.environ.pop("CODEX_AGENT_RUN_ID", None)
        result = mod.notify_tracker_turn_complete(0)
        assert result is False, f"Expected False, got {result}"


def test_notify_tracker_turn_complete_passes_token_without_queue_id(monkeypatch, tmp_path):
    """notify_tracker_turn_complete should use CODEX_AGENT_RUN_ID for direct Codex hooks."""
    fake_home = tmp_path
    tracker = fake_home / ".local/bin/codex-agent-tracker"
    tracker.parent.mkdir(parents=True)
    tracker.write_text("#!/bin/sh\n", encoding="utf-8")
    calls = []

    def fake_home_func():
        """Return a temporary home containing a fake tracker."""
        return fake_home

    def fake_run(command, **kwargs):
        """Capture the tracker invocation without running it."""
        calls.append((command, kwargs))
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(Path, "home", fake_home_func)
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setenv("CODEX_AGENT_QUEUE_ID", "")
    monkeypatch.setenv("CODEX_AGENT_RUN_ID", "codex-123")

    assert mod.notify_tracker_turn_complete(0) is True
    assert calls[0][0] == [
        str(tracker),
        "turn-complete",
        "--status",
        "0",
        "--token",
        "codex-123",
    ]


def test_project_name_from_prefers_env_then_cwd():
    """project_name_from should prefer env metadata, then fall back to cwd basename."""
    old = os.environ.get("CODEX_AGENT_PROJECT_NAME")
    try:
        os.environ["CODEX_AGENT_PROJECT_NAME"] = "agent_command_center"
        assert mod.project_name_from({"cwd": "/tmp/other"}) == "agent_command_center"
        os.environ["CODEX_AGENT_PROJECT_NAME"] = ""
        os.environ.pop("CODEX_AGENT_PROJECT_PATH", None)
        assert mod.project_name_from({"cwd": "/home/mk/projects/demo_repo"}) == "demo_repo"
    finally:
        if old is None:
            os.environ.pop("CODEX_AGENT_PROJECT_NAME", None)
        else:
            os.environ["CODEX_AGENT_PROJECT_NAME"] = old


def test_handle_claude_hook_routes_events_to_tracker_announce():
    """SessionStart/Stop should map to start/finish tracker announcements."""
    import unittest.mock as mock

    calls = []

    def fake_announce(event, label, project_name, project_path, voice, codex_home, model_name=""):
        """Record the announcement parameters and report success."""
        calls.append((event, label, project_name))
        return True

    old = os.environ.get("CODEX_AGENT_PROJECT_NAME")
    os.environ["CODEX_AGENT_PROJECT_NAME"] = "agent_command_center"
    try:
        with mock.patch.object(mod, "play_tracker_announce", fake_announce):
            assert mod.handle_claude_hook("SessionStart", {"cwd": "/x"}) == 0
            assert mod.handle_claude_hook("Stop", {"cwd": "/x"}) == 0
            assert mod.handle_claude_hook("SubagentStop", {"cwd": "/x"}) == 0
    finally:
        if old is None:
            os.environ.pop("CODEX_AGENT_PROJECT_NAME", None)
        else:
            os.environ["CODEX_AGENT_PROJECT_NAME"] = old

    assert calls == [
        ("start", "claude", "agent_command_center"),
        ("finish", "claude", "agent_command_center"),
    ], f"Unexpected announce calls: {calls}"


def test_main_reads_claude_stop_hook_from_stdin():
    """main() should treat stdin hook_event_name payloads as Claude hooks."""
    proc = subprocess.run(
        [sys.executable, "./scripts/notify_agent.py"],
        input=json.dumps({"hook_event_name": "Stop", "cwd": "/tmp"}),
        capture_output=True,
        text=True,
        env={**os.environ, "CODEX_AGENT_PROJECT_NAME": "agent_command_center"},
    )
    assert proc.returncode == 0, proc.stderr


def test_play_tracker_voice_returns_false_when_tracker_missing():
    """play_tracker_voice should return False when tracker binary is missing."""
    import unittest.mock as mock

    with tempfile.TemporaryDirectory() as td:
        fake_home_path = Path(td)

        def fake_home_func():
            """Provide a test double for home func."""
            return fake_home_path

        with mock.patch.object(Path, 'home', fake_home_func):
            result = mod.play_tracker_voice("test", "af_heart", fake_home_path)
            assert result is False, f"Expected False, got {result}"


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    passed = failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
            passed += 1
        except Exception as e:
            print(f"  FAIL: {test_fn.__doc__} — {e}")
            failed += 1
    print(f"\nResults: {passed} passed, {failed} failed")
    sys.exit(failed)
