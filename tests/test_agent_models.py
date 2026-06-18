#!/usr/bin/env python3
"""Tests for launcher model catalogs, flags, and exact CLI forwarding."""

from __future__ import annotations

import importlib.util
import io
import sys
from contextlib import contextmanager, redirect_stdout
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def load_module(name: str, path: Path):
    """Load one repository script as a Python module."""
    sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_catalog_contains_current_exact_model_ids():
    """Static catalogs should match the current official Codex and Claude IDs."""
    catalog = load_module("agent_model_catalog_test", SCRIPTS / "agent_model_catalog.py")

    assert [spec.model for spec in catalog.MODEL_CATALOGS["codex"]] == [
        "gpt-5.5",
        "gpt-5.4",
        "gpt-5.4-mini",
        "gpt-5.3-codex-spark",
    ]
    assert [spec.model for spec in catalog.MODEL_CATALOGS["claude"]] == [
        "claude-fable-5",
        "claude-mythos-5",
        "claude-mythos-preview",
        "claude-opus-4-8",
        "claude-sonnet-4-6",
        "claude-haiku-4-5-20251001",
    ]


def test_kilo_filter_accepts_only_free_tool_capable_text_models():
    """Kilo filtering should reject paid, non-text, and non-agent models."""
    catalog = load_module("agent_model_catalog_filter_test", SCRIPTS / "agent_model_catalog.py")
    base = {
        "pricing": {"prompt": "0", "completion": "0"},
        "architecture": {"output_modalities": ["text"]},
        "supported_parameters": ["tools"],
    }

    assert catalog._is_free_agent_model(base)
    assert not catalog._is_free_agent_model({**base, "pricing": {"prompt": "0.1", "completion": "0"}})
    assert not catalog._is_free_agent_model({**base, "architecture": {"output_modalities": ["audio"]}})
    assert not catalog._is_free_agent_model({**base, "supported_parameters": ["temperature"]})


def test_model_shortcuts_parse_to_exact_ids():
    """Friendly launcher flags should become exact model parser values."""
    tracker = load_module("codex_agent_tracker_model_parse", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "-gpt-5.5", "fix"]).model == "gpt-5.5"
    assert tracker.parse_args(["cca", "-opus-4.8", "fix"]).model == "claude-opus-4-8"
    assert tracker.parse_args(["cca", "-fable", "fix"]).model == "claude-fable-5"
    assert tracker.parse_args(["cca", "-fable5", "fix"]).model == "claude-fable-5"
    assert tracker.parse_args(["cca", "-mythos-5", "fix"]).model == "claude-mythos-5"
    assert tracker.parse_args(["ka", "-auto-free", "fix"]).model == "kilo-auto/free"


def test_commit_aliases_default_to_cheapest_models_and_allow_overrides():
    """Commit aliases should be economical unless an explicit model is selected."""
    tracker = load_module("codex_agent_tracker_commit_models", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["cac"]).model == "gpt-5.4-mini"
    assert tracker.parse_args(["ccc"]).model == "claude-haiku-4-5-20251001"
    assert tracker.parse_args(["kac"]).model == "kilo-auto/free"
    assert tracker.parse_args(["cac", "-gpt-5.5"]).model == "gpt-5.5"
    assert tracker.parse_args(["ccc", "-opus-4.8"]).model == "claude-opus-4-8"
    assert tracker.parse_args(["kac", "-nex-n2-pro"]).model == "nex-agi/nex-n2-pro:free"


def test_launch_agent_forwards_exact_model_flags(monkeypatch):
    """Each runtime should receive its native model option and exact ID."""
    tracker = load_module("codex_agent_tracker_model_launch", SCRIPTS / "codex-agent-tracker")
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, command)),
    )

    tracker.launch_agent("codex", "fix", model="gpt-5.5")
    tracker.launch_agent("claude", "fix", model="claude-opus-4-8")
    tracker.launch_agent("kilo", "fix", model="kilo-auto/free")

    assert commands[0][1][1:3] == ["-m", "gpt-5.5"]
    assert commands[0][1][-1] == "fix"
    assert commands[1][1][2:4] == ["--model", "claude-opus-4-8"]
    assert commands[1][1][-1] == "fix"
    assert commands[2][1][3:5] == ["--model", "kilo-auto/free"]
    assert commands[2][1][-1] == "fix"


def test_launcher_ls_prints_models_without_launching(monkeypatch):
    """The ca, cca, and ka ls forms should return model lists directly."""
    tracker = load_module("codex_agent_tracker_model_ls", SCRIPTS / "codex-agent-tracker")
    monkeypatch.setattr(
        tracker,
        "format_model_list",
        lambda kind, command, refresh_kilo=False: f"{command}:{kind}:{refresh_kilo}",
    )

    for command, handler, expected in (
        ("ca", tracker.cmd_launch_codex, "ca:codex:False\n"),
        ("cca", tracker.cmd_launch_claude, "cca:claude:False\n"),
        ("ka", tracker.cmd_launch_kilo, "ka:kilo:True\n"),
    ):
        output = io.StringIO()
        with redirect_stdout(output):
            result = handler(tracker.parse_args([command, "ls"]))
        assert result == 0
        assert output.getvalue() == expected


def test_installer_copies_model_catalog_module():
    """Clean installs should place the catalog beside the tracker executable."""
    source = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert 'agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"' in source


def test_spoken_model_name_uses_catalog_labels():
    """Catalog model IDs, flags, and aliases should resolve to TTS-ready labels."""
    catalog = load_module("agent_model_catalog_spoken_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.spoken_model_name("claude", "claude-fable-5") == "Claude Fable 5"
    assert catalog.spoken_model_name("claude", "fable") == "Claude Fable 5"
    assert catalog.spoken_model_name("claude", "haiku") == "Claude Haiku 4 point 5"
    assert catalog.spoken_model_name("claude", "opus") == "Claude Opus 4 point 8"
    assert catalog.spoken_model_name("codex", "gpt-5.5") == "GPT 5 point 5"
    assert catalog.spoken_model_name("kilo", "kilo-auto/free") == "Auto Free"


def test_spoken_model_name_humanizes_unknown_ids():
    """Unknown model IDs should be spoken as readable words, not raw slugs."""
    catalog = load_module("agent_model_catalog_spoken_fallback_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.spoken_model_name("qwen", "qwen3-coder-30b") == "Qwen3 Coder 30b"
    assert catalog.spoken_model_name("kilo", "acme/super-model:free") == "Super Model"
    assert catalog.spoken_model_name("codex", "gpt-6-mini") == "GPT 6 Mini"
    assert catalog.spoken_model_name("kilo", "provider/step-3.7-flash:free") == "Step 3 point 7 Flash"
    assert catalog.spoken_model_name("claude", "") == ""
