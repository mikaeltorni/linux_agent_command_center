#!/usr/bin/env python3
"""Tests for agent tmux session registry, launch wrap, and session list."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

import tracker_sessions


ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"
SCRATCH = Path("/tmp/grok-goal-d248fb58ca02/implementer")


def load_tracker_module():
    """Import the executable tracker script for direct helper testing."""
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_sessions", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_sessions", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_sessions_enabled_respects_env(monkeypatch):
    monkeypatch.delenv("AGENT_COMMAND_CENTER_SESSIONS", raising=False)
    assert tracker_sessions.sessions_enabled() is False
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    assert tracker_sessions.sessions_enabled() is True


def test_record_list_and_touch_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    entry = tracker_sessions.record_session(
        kind="codex",
        project_path="/tmp/demo",
        project_name="demo",
        summary="Fix parser bug",
        tmux_name="acc-codex-deadbeef",
        session_id="deadbeefcafebabe",
        root=tmp_path,
    )
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["summary"] == "Fix parser bug"
    assert rows[0]["project_path"] == "/tmp/demo"
    touched = tracker_sessions.touch_last_opened(entry["id"], root=tmp_path)
    assert touched is not None
    assert touched["last_opened_at"] >= entry["last_opened_at"]


def test_resolve_summary_label_uses_feature_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    label_path = tracker_sessions._feature_label_path(tmp_path, "/repo", "launch-1")
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("Summarized task", encoding="utf-8")
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="launch-1",
        raw_prompt="ignored now",
        root=tmp_path,
    ) == "Summarized task"
    assert tracker_sessions.resolve_summary_label(
        "/repo",
        "codex",
        feature_key="",
        raw_prompt="raw prompt text",
        root=tmp_path,
    ) == "RAW:raw prompt text"


def test_format_plain_row_contains_required_fields():
    row = tracker_sessions.format_plain_row(
        {
            "summary": "Add sessions",
            "project_path": "/home/user/proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "grok",
            "tmux_name": "acc-grok-abc",
            "id": "abc123",
        }
    )
    assert "Add sessions" in row
    assert "/home/user/proj" in row
    assert "2026-07-08T12:00:00+00:00" in row


def test_wrap_launch_in_tmux_creates_session_and_attaches(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    calls: list[list[str]] = []

    def fake_run(argv, check=False):
        calls.append(list(argv))
        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda _name: "/usr/bin/tmux")
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)
    monkeypatch.setattr(tracker_sessions.subprocess, "run", fake_run)

    def fake_attach(_name):
        raise SystemExit(0)

    monkeypatch.setattr(tracker_sessions, "attach_tmux_session", fake_attach)

    with pytest.raises(SystemExit) as exc:
        tracker_sessions.wrap_launch_in_tmux(
            kind="openrouter",
            project_path="/repo",
            project_name="repo",
            env={"CODEX_AGENT_FEATURE_KEY": "k1"},
            command=["openrouter", "fix", "tests"],
            summary="Fix tests",
            tracker_executable="/bin/agent-command-center",
            root=tmp_path,
        )
    assert exc.value.code == 0
    assert calls
    assert calls[0][:4] == ["tmux", "new-session", "-d", "-s"]
    assert calls[0][5:7] == ["-c", "/repo"]
    assert calls[0][7] == "/bin/agent-command-center"
    assert calls[0][8] == "session-exec"
    assert "--" not in calls[0]
    assert calls[0][-3:] == ["openrouter", "fix", "tests"]
    rows = tracker_sessions.list_sessions(root=tmp_path)
    assert rows[0]["summary"] == "Fix tests"
    assert rows[0]["project_path"] == "/repo"


@pytest.mark.parametrize("kind", ["codex", "claude", "qwen", "grok", "openrouter", "nvidia"])
def test_exec_agent_command_wraps_covered_kinds(monkeypatch, tmp_path, kind):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    wrapped: list[dict] = []

    def fake_wrap(**kwargs):
        wrapped.append(kwargs)
        return 0

    monkeypatch.setattr(tracker, "wrap_launch_in_tmux", fake_wrap)
    monkeypatch.setattr(tracker, "_exec_agent_command_impl", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("should not exec")))

    with pytest.raises(SystemExit) as exc:
        tracker.exec_agent_command(
            kind,
            "/repo",
            {"CODEX_AGENT_PROJECT_NAME": "repo", "CODEX_AGENT_FEATURE_KEY": "k"},
            [tracker.AGENT_TYPES[kind]["command"], "do", "work"],
        )
    assert exc.value.code == 0
    assert wrapped[0]["kind"] == kind
    assert wrapped[0]["project_path"] == "/repo"


def test_exec_agent_command_skips_wrap_when_session_run_active(monkeypatch, tmp_path):
    tracker = load_tracker_module()
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSIONS", "1")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_SESSION_RUN", "1")
    called = {"direct": False}

    def fake_direct(kind, project_path, env, command):
        called["direct"] = True

    monkeypatch.setattr(tracker, "_exec_agent_command_impl", fake_direct)
    monkeypatch.setattr(
        tracker,
        "wrap_launch_in_tmux",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("should not wrap")),
    )
    tracker.exec_agent_command("codex", "/repo", {}, ["codex", "hi"])
    assert called["direct"] is True


def test_sessions_list_plain_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    tracker_sessions.record_session(
        kind="grok",
        project_path="/seed/repo",
        project_name="repo",
        summary="Seed summary label",
        tmux_name="acc-grok-seed0001",
        session_id="seed0001",
        root=tmp_path,
    )
    env = os.environ.copy()
    env["CODEX_AGENT_TRACKER_STATE_DIR"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(TRACKER_PATH), "sessions", "list", "--plain"],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode == 0
    assert "Seed summary label" in result.stdout
    assert "/seed/repo" in result.stdout
    assert "2026" in result.stdout


def test_installer_registers_default_on_agent_sessions_component():
    components = (ROOT / "installer" / "components.sh").read_text(encoding="utf-8")
    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"agent_sessions|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "agent_sessions"
    assert fields[2] == "on"
    assert fields[3] == "configure_agent_sessions"


def test_installer_wires_super_s_hotkey():
    source = (ROOT / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert "<Super>s" in source
    assert "custom-keybindings" in source
    assert "acc-agent-sessions" in source
    assert "AGENT_COMMAND_CENTER_SESSIONS=1" in source
    assert "/bin/bash" in source
    assert "acc_sessions_ensure_gui_env" in source


def test_browse_uses_zenity_overlay_without_tty(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("DISPLAY", ":0")
    rows = [
        {
            "id": "sess1",
            "summary": "Overlay task",
            "project_path": "/proj",
            "project_name": "proj",
            "last_opened_at": "2026-07-08T12:00:00+00:00",
            "kind": "codex",
            "tmux_name": "acc-codex-sess1",
        }
    ]
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "pick_session_zenity", lambda _rows: "sess1")
    attached: list[str] = []
    monkeypatch.setattr(
        tracker_sessions,
        "attach_session_in_new_terminal",
        lambda session_id, root=None: attached.append(session_id) or 0,
    )
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: False)

    assert tracker_sessions.browse_sessions_interactive(rows) == 0
    assert attached == ["sess1"]


def test_browse_empty_sessions_shows_zenity_info(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    called: list[str] = []
    monkeypatch.setattr(tracker_sessions.shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    monkeypatch.setattr(tracker_sessions, "zenity_info", lambda message: called.append(message))
    monkeypatch.setattr(tracker_sessions.sys.stdin, "isatty", lambda: False)

    assert tracker_sessions.browse_sessions_interactive([]) == 0
    assert called and "No agent sessions recorded yet" in called[0]


def test_session_exec_strips_double_dash_before_agent_command(monkeypatch):
    tracker = load_tracker_module()
    captured: dict[str, list[str]] = {}

    def fake_impl(kind, project_path, env, command):
        captured["command"] = command
        raise SystemExit(0)

    monkeypatch.setattr(tracker, "_exec_agent_command_impl", fake_impl)
    args = tracker.parse_args(
        [
            "session-exec",
            "--kind",
            "codex",
            "--project",
            "/repo",
            "--env-json",
            "{}",
            "--",
            "codex",
            "fix",
            "bug",
        ]
    )
    with pytest.raises(SystemExit):
        tracker.cmd_session_exec(args)
    assert captured["command"] == ["codex", "fix", "bug"]