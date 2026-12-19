"""test_agent_sessions checks: history_defaults scenarios (split from tests/test_agent_sessions.py)."""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)


def test_new_tmux_pane_has_maximum_history_before_output(monkeypatch, tmp_path):
    """A fresh server and later sessions retain output beyond tmux's default cap."""
    import shutil
    import time

    if not shutil.which("tmux"):
        pytest.skip("tmux is unavailable")
    real_run = subprocess.run
    socket = str(tmp_path / "tmux.sock")
    config = tmp_path / "tmux.conf"
    config.write_text("set -g history-limit 20\n", encoding="utf-8")

    def isolated_run(argv, **kwargs):
        assert argv[0] == "tmux"
        return real_run(["tmux", "-S", socket, "-f", str(config), *argv[1:]], **kwargs)

    monkeypatch.setattr(tracker_sessions.subprocess, "run", isolated_run)
    try:
        for name in ("first", "second"):
            assert tracker_sessions.create_tmux_agent_session(
                name, str(tmp_path),
                ["bash", "--noprofile", "--norc", "-c",
                 "printf 'BEGIN-HISTORY\\n'; seq 1 3000; printf 'END-HISTORY\\n'; sleep 30"],
            ) == 0
            deadline = time.monotonic() + 5
            while True:
                captured = isolated_run(
                    ["tmux", "capture-pane", "-p", "-S", "-", "-t", name],
                    capture_output=True, text=True, check=True,
                ).stdout
                if "END-HISTORY" in captured or time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            assert "END-HISTORY" in captured
            assert "BEGIN-HISTORY" in captured
            limit = isolated_run(
                ["tmux", "display-message", "-p", "-t", name, "#{history_limit}"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            assert limit == "2147483647"
    finally:
        real_run(["tmux", "-S", socket, "kill-server"], capture_output=True, check=False)


@pytest.mark.parametrize("kind", ["qwen", "api", "openrouter", "nvidia", "grok", "claude", "cline", "opencode"])
def test_native_launch_applies_history_defaults_without_changing_prompt(monkeypatch, tmp_path, kind):
    """The final execution boundary covers fresh, raw, and restored harnesses."""
    tracker = load_tracker_module()
    captured = {}
    monkeypatch.setattr(tracker, "require_git_project_root", lambda *_: None)
    monkeypatch.setattr(tracker.os, "chdir", lambda *_: None)
    monkeypatch.setattr(tracker, "load_claude_oauth_token", lambda env: env)
    monkeypatch.setattr(tracker, "cmd_start", lambda *_: None)
    monkeypatch.setattr(tracker, "cmd_finish", lambda *_: None)
    monkeypatch.setattr(tracker, "append_log", lambda *_: None)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    for key in ("CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN", "CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL"):
        monkeypatch.delenv(key, raising=False)

    def fake_run(command, env, **kwargs):
        captured.update(command=command, env=env)
        return subprocess.CompletedProcess(command, 0)

    def fake_exec(_file, command, env):
        fake_run(command, env)
        raise SystemExit(0)

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker.os, "execvpe", fake_exec)
    prompt = "explain --help and $literal words"
    command = [kind, "--model", "chosen-model", prompt]
    with pytest.raises(SystemExit) as result:
        tracker.cmd_session_exec(argparse.Namespace(
            kind=kind, project=str(tmp_path), env_json='{}', command=command,
        ))
    assert result.value.code == 0
    actual = captured["command"]
    assert actual[-3:] == command[-3:]
    if kind in {"qwen", "api", "openrouter", "nvidia"}:
        assert actual[1:3] == ["-c", "tui.terminal_resize_reflow_max_rows=2147483647"]
    elif kind == "grok":
        assert actual[1:3] == ["--minimal", "--no-alt-screen"]
    elif kind == "opencode":
        assert actual == command
        assert "--replay-limit" not in actual
    elif kind == "claude":
        assert captured["env"]["CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN"] == "1"
        assert captured["env"]["CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL"] == "1"
    else:
        assert actual == command  # Cline already defaults to native terminal output.


@pytest.mark.parametrize("kind", ["codex", "qwen", "api", "openrouter", "nvidia", "grok", "claude", "cline", "opencode"])
def test_history_defaults_leave_information_probes_untouched(kind):
    tracker = load_tracker_module()
    env = {}
    for flag in ("--help", "--version", "-h", "-V"):
        argv = [kind, flag]
        assert tracker.terminal_history_command(kind, argv, env) == argv
        assert env == {}


def test_history_defaults_preserve_explicit_modes_and_headless_commands():
    """Keep explicit renderer flags and non-interactive subcommands unchanged.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    tracker = load_tracker_module()
    for argv in (
        ["grok", "--minimal", "--no-alt-screen", "two words"],
        ["grok", "--print", "two words"],
        ["opencode", "run", "two words"],
        ["opencode", "export", "session-id"],
        ["opencode", "mini", "--no-replay"],
        ["opencode", "--mini=false"],
        ["opencode", "mini", "--replay-limit", "500"],
    ):
        assert tracker.terminal_history_command(argv[0], argv, {}) == argv
    env = {"CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN": "0", "CLAUDE_CODE_DISABLE_VIRTUAL_SCROLL": "0"}
    assert tracker.terminal_history_command("claude", ["claude", "--resume", "id"], env) == ["claude", "--resume", "id"]
    assert set(env.values()) == {"0"}
    for argv in (["qwen"], ["qwen", "resume", "id"], ["qwen", "-c", "tui.terminal_resize_reflow_max_rows=50", "two words"]):
        assert tracker.terminal_history_command("qwen", argv, {}) == [argv[0], "-c", "tui.terminal_resize_reflow_max_rows=2147483647", *argv[1:]]
    print(None)
