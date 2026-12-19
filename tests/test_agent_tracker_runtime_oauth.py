"""test_agent_tracker_runtime checks: oauth scenarios (split from tests/test_agent_tracker_runtime.py)."""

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


def test_claude_oauth_token_loader_reads_only_a_private_file(monkeypatch, tmp_path):
    """A valid token is added at launch time without changing persisted metadata."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("long-lived-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    logs: list[str] = []
    monkeypatch.setattr(tracker, "append_log", logs.append)

    metadata = {
        "CODEX_AGENT_PROJECT_NAME": "repo",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file),
    }
    loaded = tracker.load_claude_oauth_token(metadata)

    assert metadata == {
        "CODEX_AGENT_PROJECT_NAME": "repo",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file),
    }
    assert loaded["CLAUDE_CODE_OAUTH_TOKEN"] == "long-lived-token"
    assert all("long-lived-token" not in message for message in logs)


def test_claude_oauth_token_loader_rejects_insecure_file(monkeypatch, tmp_path):
    """World-readable token files are ignored rather than passed to Claude."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("long-lived-token\n", encoding="utf-8")
    token_file.chmod(0o644)
    logs: list[str] = []
    monkeypatch.setattr(tracker, "append_log", logs.append)

    loaded = tracker.load_claude_oauth_token(
        {"CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file)}
    )

    assert "CLAUDE_CODE_OAUTH_TOKEN" not in loaded
    assert any("not private" in message for message in logs)


def test_claude_oauth_token_loader_prefers_explicit_environment(monkeypatch, tmp_path):
    """An explicitly supplied token wins and avoids reading the fallback file."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("file-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    loaded = tracker.load_claude_oauth_token(
        {
            "CLAUDE_CODE_OAUTH_TOKEN": "environment-token",
            "CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file),
        }
    )

    assert loaded["CLAUDE_CODE_OAUTH_TOKEN"] == "environment-token"


def test_claude_oauth_token_is_loaded_at_the_child_launch_boundary(monkeypatch, tmp_path):
    """The final native child receives the token without persisting it in metadata."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("child-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    captured: dict[str, object] = {}
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(tracker.os, "chdir", lambda _path: None)
    monkeypatch.setattr(tracker, "cmd_start", lambda _args: None)
    monkeypatch.setattr(tracker, "cmd_finish", lambda _args: None)
    monkeypatch.setattr(tracker, "append_log", lambda _message: None)

    def fake_run(command, env, check):
        captured.update(command=command, env=env, check=check)
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)

    with pytest.raises(SystemExit) as exc:
        tracker._exec_agent_command_impl(
            "claude",
            "/repo",
            {"CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file)},
            ["/usr/bin/claude"],
        )

    assert exc.value.code == 0
    assert captured["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "child-token"
