"""test_agent_tracker_runtime checks: models scenarios (split from tests/test_agent_tracker_runtime.py)."""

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


def test_default_model_for_kind_uses_pinned_codex_and_runtime_configs(monkeypatch, tmp_path):
    """Codex uses GPT-6.2 Sol by default while other providers read their configs.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated temporary directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "config.toml").write_text('model = "gpt-5.5"\n', encoding="utf-8")
    claude_home = tmp_path / "claude"
    claude_home.mkdir()
    (claude_home / "settings.json").write_text(json.dumps({"model": "haiku"}), encoding="utf-8")
    monkeypatch.setitem(tracker.AGENT_TYPES["codex"], "codex_home", str(codex_home))
    monkeypatch.setitem(tracker.AGENT_TYPES["claude"], "codex_home", str(claude_home))
    monkeypatch.setenv("QWEN_CODEX_LMSTUDIO_MODEL", "qwen3-coder-30b")
    monkeypatch.setenv("CLAUDE_MODEL", "sonnet-5[1m]")

    assert tracker.default_model_for_kind("codex") == "gpt-6.3-astra"
    assert tracker.default_model_for_kind("claude") == "sonnet-5[1m]"
    assert tracker.default_model_for_kind("qwen") == "qwen3-coder-30b"
    monkeypatch.delenv("CLAUDE_MODEL")
    assert tracker.default_model_for_kind("claude") == "haiku"
    print(None)


def test_claude_model_env_survives_tracked_launch_boundary(monkeypatch, tmp_path):
    """CLAUDE_MODEL becomes both a model flag and persistent tmux metadata."""

    tracker = load_tracker_module()
    captured: dict[str, object] = {}

    @contextmanager
    def fake_locked_state():
        """Provide empty tracker state for the launch."""

        yield {}

    monkeypatch.setenv("CLAUDE_MODEL", "sonnet-5[1m]")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker, "active_project_instance_number", lambda state, path, kind: 1
    )
    monkeypatch.setattr(tracker, "pxpipe_proxy_available", lambda: False)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: captured.update(
            kind=kind,
            project_path=project_path,
            env=env,
            command=command,
        ),
    )

    result = tracker.launch_agent("claude", "check environment")

    assert result == 127
    assert captured["kind"] == "claude"
    assert captured["project_path"] == "/repo"
    assert captured["env"]["CLAUDE_MODEL"] == "sonnet-5[1m]"
    assert captured["command"] == [
        tracker.AGENT_TYPES["claude"]["command"],
        "--dangerously-skip-permissions",
        "--model",
        "sonnet-5[1m]",
        "check environment",
    ]


def test_default_model_for_kind_reads_openrouter_and_nvidia_env(monkeypatch, tmp_path):
    """OpenRouter/NVIDIA/Grok default models come from documented env vars."""
    tracker = load_tracker_module()
    monkeypatch.setenv("OPENROUTER_CODEX_MODEL", "openai/gpt-6-astra")
    monkeypatch.setenv("NVIDIA_CODEX_MODEL", "deepseek-ai/deepseek-v4-pro")
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-4.6")
    assert tracker.default_model_for_kind("openrouter") == "openai/gpt-6-astra"
    assert tracker.default_model_for_kind("nvidia") == "deepseek-ai/deepseek-v4-pro"
    assert tracker.default_model_for_kind("grok") == "grok-4.6"
    # Clearing OpenRouter/NVIDIA falls back to empty; Grok keeps its shipped default.
    monkeypatch.delenv("OPENROUTER_CODEX_MODEL", raising=False)
    monkeypatch.delenv("NVIDIA_CODEX_MODEL", raising=False)
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)
    assert tracker.default_model_for_kind("openrouter") == ""
    assert tracker.default_model_for_kind("nvidia") == ""
    assert tracker.default_model_for_kind("grok") == "grok-4.6"


def test_agent_metadata_env_keeps_dotted_model_version(monkeypatch, tmp_path):
    """Keep punctuation in the model label produced for a fresh launch.

    Parameters: monkeypatch - override launcher home; tmp_path - isolated runtime home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "config.toml").write_text('model = "gpt-5.5"\n', encoding="utf-8")
    monkeypatch.setitem(tracker.AGENT_TYPES["codex"], "codex_home", str(codex_home))

    env = tracker.agent_metadata_env("codex", "/repo", "Example Project", 1)

    assert env["ACC_MODEL_NAME"] == "GPT 6.3 Astra"
    print(None)


def test_persisted_lmstudio_model_resolves_profile_id_to_model_key(monkeypatch, tmp_path):
    """A standalone `qwen4-35b-a3b` selection should resolve to its model key for later `qa`.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated home root.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.Path, "home", classmethod(lambda cls: tmp_path))
    _write_lmstudio_selection(tmp_path, "qwen4-35b-a3b")

    assert tracker.persisted_lmstudio_model() == "qwen4-35b-a3b"
    print(None)


def test_persisted_lmstudio_model_missing_state_returns_empty(monkeypatch, tmp_path):
    """Without a persisted selection the resolver yields an empty string."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.Path, "home", classmethod(lambda cls: tmp_path))

    assert tracker.persisted_lmstudio_model() == ""
