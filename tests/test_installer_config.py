"""Tests for Agent Command Center install-time config helpers."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "installer_config.py"


def load_module():
    """Load the installer config helper module from the scripts directory."""
    spec = importlib.util.spec_from_file_location("installer_config", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_copy_openrouter_key_preserves_unrelated_env_values(tmp_path):
    """Copy only OPENROUTER_API_KEY and keep unrelated target values."""
    mod = load_module()
    source = tmp_path / ".env"
    target = tmp_path / "openrouter.env"
    source.write_text("OTHER=source\nexport OPENROUTER_API_KEY=secret\n", encoding="utf-8")
    target.write_text("KEEP=1\nOPENROUTER_API_KEY=old\n", encoding="utf-8")

    assert mod.copy_openrouter_key(source, target) is True

    assert target.read_text(encoding="utf-8") == "KEEP=1\nexport OPENROUTER_API_KEY=secret\n"
    assert oct(target.stat().st_mode & 0o777) == "0o600"


def test_configure_claude_notifications_removes_legacy_notify_and_preserves_hooks(tmp_path):
    """Claude notification wiring should remove retired hooks without duplication."""
    mod = load_module()
    settings_file = tmp_path / ".claude" / "settings.json"
    agents_script = tmp_path / ".claude" / "load_project_agents.py"
    settings_file.parent.mkdir()
    settings_file.write_text(
        json.dumps(
            {
                "hooks": {
                    "SessionStart": [
                        {
                            "matcher": "",
                            "hooks": [
                                {"type": "command", "command": f"python3 {settings_file.parent / 'notify_agent.py'}"},
                                {"type": "command", "command": "echo keep"},
                            ],
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    mod.configure_claude_notifications(settings_file, agents_script)
    mod.configure_claude_notifications(settings_file, agents_script)

    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    commands = [
        hook["command"]
        for entry in settings["hooks"]["SessionStart"]
        for hook in entry["hooks"]
    ]
    assert f"python3 {settings_file.parent / 'notify_agent.py'}" not in commands
    assert "echo keep" in commands
    assert commands.count(f"python3 {agents_script}") == 1


def test_configure_claude_attribution_forces_canonical_values_and_keeps_keys(tmp_path):
    """Claude attribution should be canonical while unrelated keys survive."""
    mod = load_module()
    settings_file = tmp_path / ".claude" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text(
        json.dumps(
            {
                "model": "claude-opus-4-8",
                "attribution": {"commit": "Co-Authored-By: Claude <leak@example.com>"},
            }
        ),
        encoding="utf-8",
    )

    mod.configure_claude_attribution(settings_file)
    mod.configure_claude_attribution(settings_file)

    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    assert settings["model"] == "claude-opus-4-8"
    assert settings["includeCoAuthoredBy"] is True
    assert settings["attribution"] == {
        "commit": "Co-Authored-By: Claude <noreply@anthropic.com>",
        "pr": "Generated with Claude Code",
        "sessionUrl": False,
    }


def test_configure_claude_attribution_backs_up_invalid_file(tmp_path):
    """An unreadable settings file is backed up before being rewritten."""
    mod = load_module()
    settings_file = tmp_path / ".claude" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text("{not valid json", encoding="utf-8")

    mod.configure_claude_attribution(settings_file)

    backup = settings_file.with_suffix(".json.invalid.bak")
    assert backup.read_text(encoding="utf-8") == "{not valid json"
    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    assert settings["attribution"]["commit"] == "Co-Authored-By: Claude <noreply@anthropic.com>"


def test_configure_codex_attribution_disables_openai_attribution(tmp_path):
    """Codex attribution edits should be idempotent and preserve other keys."""
    mod = load_module()
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'model = "gpt-5"\n\n[features]\nother_flag = true\n',
        encoding="utf-8",
    )

    first = mod.configure_codex_attribution(config_file)
    second = mod.configure_codex_attribution(config_file)

    assert first == second
    text = config_file.read_text(encoding="utf-8")
    assert 'commit_attribution = ""' in text
    assert "codex_git_commit = false" in text
    assert "other_flag = true" in text
    assert 'model = "gpt-5"' in text
    assert text.count("codex_git_commit") == 1
    assert text.count("[features]") == 1


def test_configure_codex_attribution_creates_features_table_when_absent(tmp_path):
    """A missing [features] table is created with the disabling flag."""
    mod = load_module()
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text('model = "gpt-5"\n', encoding="utf-8")

    mod.configure_codex_attribution(config_file)

    text = config_file.read_text(encoding="utf-8")
    assert "[features]" in text
    assert "codex_git_commit = false" in text
