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
        "gpt-6-astra",
        "gpt-5.6-sol",
        "gpt-5.6-terra",
        "gpt-5.6-luna",
        "gpt-5.5",
        "gpt-5.4",
        "gpt-5.4-mini",
        "gpt-5.3-codex-spark",
    ]
    assert [spec.model for spec in catalog.MODEL_CATALOGS["claude"]] == [
        "fable[1m]",
        "claude-mythos-5",
        "claude-mythos-preview",
        "opus[1m]",
        "sonnet-5[1m]",
        "sonnet-4-6[1m]",
        "claude-haiku-4-5-20251001",
    ]
    assert [spec.model for spec in catalog.MODEL_CATALOGS["grok"]] == [
        "grok-composer-2.5-fast",
        "grok-4.6",
        "grok-4.5",
    ]


def test_model_shortcuts_parse_to_exact_ids():
    """Friendly launcher flags should become exact model parser values."""
    tracker = load_module("codex_agent_tracker_model_parse", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "-gpt-5.5", "fix"]).model == "gpt-5.5"
    assert tracker.parse_args(["cca", "-opus-5", "fix"]).model == "opus[1m]"
    assert tracker.parse_args(["cca", "-fable", "fix"]).model == "fable[1m]"
    assert tracker.parse_args(["cca", "-fable5", "fix"]).model == "fable[1m]"
    assert tracker.parse_args(["cca", "-mythos-5", "fix"]).model == "claude-mythos-5"
    assert tracker.parse_args(["cca", "-sonnet-5", "fix"]).model == "sonnet-5[1m]"
    assert tracker.parse_args(["cca", "-sonnet5", "fix"]).model == "sonnet-5[1m]"
    assert tracker.parse_args(["ga", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["ga", "-grok", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok46", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok-4.6", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["ga", "-grok45", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["ga", "-grok-4.5", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gr", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["gr", "-grok", "fix", "the", "bug"]).model == "grok-4.6"
    assert tracker.parse_args(["gr", "-grok", "fix", "the", "bug"]).prompt == [
        "fix",
        "the",
        "bug",
    ]
    assert tracker.parse_args(["gra", "-grok", "task"]).model == "grok-4.6"
    assert tracker.parse_args(["gra", "-grok45", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gra", "-grok-4.5", "task"]).model == "grok-4.5"
    assert tracker.parse_args(["gac", "-comp", "task"]).model == "grok-composer-2.5-fast"
    assert tracker.parse_args(["gac", "-grok", "commit"]).model == "grok-4.6"
    assert tracker.parse_args(["gac", "-grok-4.5", "task"]).model == "grok-4.5"
    # Multi-word prompts after -comp stay prompt text, not model fragments.
    assert tracker.parse_args(["ga", "-comp", "fix", "the", "bug"]).prompt == [
        "fix",
        "the",
        "bug",
    ]

def test_gpt6_astra_aliases_parse_to_exact_id():
    """-astra, -6 and the long -gpt-6-astra flag all select GPT-6 Astra."""
    tracker = load_module("codex_agent_tracker_gpt6_astra", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "-astra", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-6", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-gpt-6", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-gpt-6-astra", "fix"]).model == "gpt-6-astra"
    # Every Codex-flag front-end shares the catalog, and the prompt survives.
    assert tracker.parse_args(["oa", "-astra", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["na", "-6", "fix"]).model == "gpt-6-astra"
    assert tracker.parse_args(["cac", "-astra"]).model == "gpt-6-astra"
    assert tracker.parse_args(["ca", "-6", "fix", "the", "bug"]).prompt == [
        "fix",
        "the",
        "bug",
    ]


def test_gpt56_short_aliases_parse_to_exact_ids():
    """Short -sol/-terra/-luna/-lr aliases map to the GPT-5.6 tiers."""
    tracker = load_module("codex_agent_tracker_gpt56_short", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "-sol", "fix"]).model == "gpt-5.6-sol"
    assert tracker.parse_args(["ca", "-terra", "fix"]).model == "gpt-5.6-terra"
    assert tracker.parse_args(["ca", "-luna", "fix"]).model == "gpt-5.6-luna"
    assert tracker.parse_args(["ca", "-lr", "fix"]).model == "gpt-5.6-luna"
    assert tracker.parse_args(["cx", "-luna", "fix"]).model == "gpt-5.6-luna"
    assert tracker.parse_args(["cx", "-lr", "fix"]).model == "gpt-5.6-luna"
    # The OpenRouter alias (oa) shares the codex catalog.
    assert tracker.parse_args(["oa", "-terra", "fix"]).model == "gpt-5.6-terra"
    assert tracker.parse_args(["na", "-sol", "fix"]).model == "gpt-5.6-sol"
    # Long forms still work alongside the short aliases.
    assert tracker.parse_args(["ca", "-gpt-5.6-sol", "fix"]).model == "gpt-5.6-sol"
    assert tracker.parse_args(["ca", "-gpt-5.6-terra", "fix"]).model == "gpt-5.6-terra"
    assert tracker.parse_args(["ca", "-gpt-5.6-luna", "fix"]).model == "gpt-5.6-luna"


def test_bare_codex_keeps_native_default_until_account_is_rate_limited():
    """No-flag Codex launches defer model selection to the account runtime."""
    tracker = load_module("codex_agent_tracker_default_model_deferred", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["ca", "fix"]).model == ""
    assert tracker.parse_args(["cx", "fix"]).model == ""


def test_bare_claude_shorthands_select_current_flagships():
    """Bare -opus/-sonnet/-haiku map to the current Opus, Sonnet, and Haiku."""
    tracker = load_module("codex_agent_tracker_shorthands", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["cca", "-opus", "fix"]).model == "opus[1m]"
    assert tracker.parse_args(["cca", "-sonnet", "fix"]).model == "sonnet-5[1m]"
    assert tracker.parse_args(["cca", "-haiku", "fix"]).model == "claude-haiku-4-5-20251001"


def test_commit_aliases_default_to_cheapest_models_and_allow_overrides():
    """Commit aliases should use the configured defaults unless overridden."""
    tracker = load_module("codex_agent_tracker_commit_models", SCRIPTS / "codex-agent-tracker")

    assert tracker.parse_args(["cac"]).model == "gpt-5.6-luna"
    assert tracker.parse_args(["cac"]).reasoning_effort == "low"
    assert tracker.parse_args(["ccc"]).model == "claude-haiku-4-5-20251001"
    assert tracker.parse_args(["cac", "-gpt-5.5"]).model == "gpt-5.5"
    assert tracker.parse_args(["ccc", "-opus-5"]).model == "opus[1m]"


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
    tracker.launch_agent("claude", "fix", model="opus[1m]")
    tracker.launch_agent("grok", "probe", model="grok-composer-2.5-fast")
    tracker.launch_agent("grok", "probe", model="grok-4.6")
    tracker.launch_agent("grok", "probe", model="grok-4.5")

    assert commands[0][1][1:3] == [
        "--yolo",
        "-m",
    ]
    assert commands[0][1][3] == "gpt-5.5"
    assert commands[0][1][-1] == "fix"
    assert commands[1][1][2:4] == ["--model", "opus[1m]"]
    assert commands[1][1][-1] == "fix"
    assert commands[2][1][3:5] == ["-m", "grok-composer-2.5-fast"]
    assert commands[2][1][-1] == "probe"
    assert commands[3][1][3:5] == ["-m", "grok-4.6"]
    assert commands[3][1][-1] == "probe"
    assert commands[4][1][3:5] == ["-m", "grok-4.5"]
    assert commands[4][1][-1] == "probe"


def test_default_codex_launch_uses_luna_when_selected_account_is_exhausted(monkeypatch):
    """A rate-limited selected account receives the Luna reserve model."""
    tracker = load_module("codex_agent_tracker_luna_fallback", SCRIPTS / "codex-agent-tracker")
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "timer_for_kind",
        lambda kind, *, instance=None: object()
        if (kind, instance) == ("codex", "3")
        else None,
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, env, command)),
    )

    tracker.launch_agent("codex", "fix the bug")

    assert commands[0][1][tracker.ACC_CODEX_INSTANCE_ENV] == "3"
    assert commands[0][2][1:3] == ["--yolo", "-m"]
    assert commands[0][2][3] == "gpt-5.6-luna"
    assert commands[0][2][-1] == "fix the bug"


def test_default_codex_launch_keeps_native_model_when_account_has_capacity(monkeypatch):
    """A healthy selected account does not receive a forced model flag."""
    tracker = load_module("codex_agent_tracker_native_default", SCRIPTS / "codex-agent-tracker")
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(
        tracker,
        "agent_metadata_env",
        lambda *args: {tracker.ACC_CODEX_INSTANCE_ENV: "3"},
    )
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "timer_for_kind", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append(command),
    )

    tracker.launch_agent("codex", "use native config")

    assert "-m" not in commands[0]
    assert commands[0][-1] == "use native config"


def test_launcher_ls_prints_models_without_launching(monkeypatch):
    """The ca and cca ls forms should return model lists directly."""
    tracker = load_module("codex_agent_tracker_model_ls", SCRIPTS / "codex-agent-tracker")
    monkeypatch.setattr(
        tracker,
        "format_model_list",
        lambda kind, command: f"{command}:{kind}",
    )

    for command, handler, expected in (
        ("ca", tracker.cmd_launch_codex, "ca:codex\n"),
        ("cca", tracker.cmd_launch_claude, "cca:claude\n"),
        ("ga", tracker.cmd_launch_grok, "ga:grok\n"),
    ):
        output = io.StringIO()
        with redirect_stdout(output):
            result = handler(tracker.parse_args([command, "ls"]))
        assert result == 0
        assert output.getvalue() == expected


def test_grok_no_flag_default_is_grok_46(monkeypatch):
    """Unset GROK_CODEX_MODEL must still resolve the shipped Grok 4.6 default."""
    tracker = load_module("codex_agent_tracker_grok_default", SCRIPTS / "codex-agent-tracker")
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)

    assert tracker.default_model_for_kind("grok") == "grok-4.6"
    # Explicit env still wins over the catalog default.
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-composer-2.5-fast")
    assert tracker.default_model_for_kind("grok") == "grok-composer-2.5-fast"


def test_catalog_resolve_grok_short_flags():
    """Catalog flag resolution is the source of truth for -comp, -grok, and aliases."""
    catalog = load_module("agent_model_catalog_resolve_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.resolve_model_flag("grok", "-comp") == "grok-composer-2.5-fast"
    assert catalog.resolve_model_flag("grok", "comp") == "grok-composer-2.5-fast"
    assert catalog.resolve_model_flag("grok", "-grok") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "grok") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "-grok46") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "grok46") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "-grok-4.6") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "grok-4.6") == "grok-4.6"
    assert catalog.resolve_model_flag("grok", "-grok45") == "grok-4.5"
    assert catalog.resolve_model_flag("grok", "grok45") == "grok-4.5"
    assert catalog.resolve_model_flag("grok", "-grok-4.5") == "grok-4.5"
    assert catalog.resolve_model_flag("grok", "grok-4.5") == "grok-4.5"
    assert catalog.DEFAULT_MODELS.get("grok") == "grok-4.6"


def test_installer_copies_model_catalog_module():
    """Clean installs should place the catalog beside the tracker executable."""
    source = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert 'agent_model_catalog.py" "$bin_dir/agent_model_catalog.py"' in source


def test_spoken_model_name_uses_catalog_labels():
    """Catalog model IDs, flags, and aliases should resolve to TTS-ready labels."""
    catalog = load_module("agent_model_catalog_spoken_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.spoken_model_name("claude", "claude-fable-5") == "Fable 5"
    assert catalog.spoken_model_name("claude", "fable") == "Fable 5"
    assert catalog.spoken_model_name("claude", "haiku") == "Haiku 4 point 5"
    assert catalog.spoken_model_name("claude", "opus") == "Opus 5"
    assert catalog.spoken_model_name("claude", "claude-sonnet-5") == "Sonnet 5"
    assert catalog.spoken_model_name("codex", "gpt-5.5") == "GPT 5 point 5"
    assert catalog.spoken_model_name("grok", "grok-composer-2.5-fast") == "Grok Composer 2 point 5"
    assert catalog.spoken_model_name("grok", "grok-4.6") == "Grok 4 point 6"
    assert catalog.spoken_model_name("grok", "grok-4.5") == "Grok 4 point 5"
    assert catalog.spoken_model_name("grok", "grok") == "Grok 4 point 6"
    assert catalog.spoken_model_name("grok", "grok46") == "Grok 4 point 6"
    assert catalog.spoken_model_name("grok", "grok45") == "Grok 4 point 5"
    assert catalog.spoken_model_name("grok", "comp") == "Grok Composer 2 point 5"


def test_spoken_model_name_humanizes_unknown_ids():
    """Unknown model IDs should be spoken as readable words, not raw slugs."""
    catalog = load_module("agent_model_catalog_spoken_fallback_test", SCRIPTS / "agent_model_catalog.py")

    assert catalog.spoken_model_name("qwen", "qwen3-coder-30b") == "Qwen3 Coder 30b"
    assert catalog.spoken_model_name("codex", "gpt-6-mini") == "GPT 6 Mini"
    assert catalog.spoken_model_name("claude", "") == ""
    # The vendor word is dropped only as a prefix, never mid-name.
    assert catalog.spoken_model_name("claude", "opus-claude-x") == "Opus Claude X"
