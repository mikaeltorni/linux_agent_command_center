"""Tests for Agent Command Center install-time config helpers."""

from __future__ import annotations

import importlib.util
import json
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "installer_config.py"


def load_module():
    """Load the installer config helper module from the scripts directory.

    Parameters: none.
    Returns: loaded installer_config module object.
    """
    print("parameters=none")
    spec = importlib.util.spec_from_file_location("installer_config", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    print(module)
    return module


def test_configure_claude_notifications_removes_legacy_notify_and_preserves_hooks(tmp_path):
    """Claude notification wiring should remove retired hooks without duplication.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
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
    print(None)


def test_configure_claude_attribution_disables_coauthor_and_keeps_keys(tmp_path):
    """Claude's co-author trailer is disabled while unrelated keys survive.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    settings_file = tmp_path / ".claude" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text(
        json.dumps(
            {
                "model": "claude-opus-5",
                "attribution": {"commit": "Co-Authored-By: Claude <leak@example.com>"},
            }
        ),
        encoding="utf-8",
    )

    mod.configure_claude_attribution(settings_file)
    mod.configure_claude_attribution(settings_file)

    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    assert settings["model"] == "claude-opus-5"
    assert settings["includeCoAuthoredBy"] is False
    assert settings["attribution"] == {
        "commit": "",
        "pr": "Generated with Claude Code",
        "sessionUrl": False,
    }
    print(None)


def test_configure_claude_attribution_backs_up_invalid_file(tmp_path):
    """An unreadable settings file is backed up before being rewritten.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    settings_file = tmp_path / ".claude" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text("{not valid json", encoding="utf-8")

    mod.configure_claude_attribution(settings_file)

    backup = settings_file.with_suffix(".json.invalid.bak")
    assert backup.read_text(encoding="utf-8") == "{not valid json"
    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    assert settings["attribution"]["commit"] == ""
    print(None)


def test_configure_codex_attribution_disables_openai_attribution(tmp_path):
    """Codex attribution edits should remove deprecated commit_attribution and preserve other keys.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'model = "gpt-5"\n\n[notice]\nhide_rate_limit_model_nudge = true\n\n'
        'commit_attribution = ""\n\n[features]\nother_flag = true\n',
        encoding="utf-8",
    )

    first = mod.configure_codex_attribution(config_file)
    second = mod.configure_codex_attribution(config_file)

    assert first == second
    text = config_file.read_text(encoding="utf-8")
    parsed = tomllib.loads(text)
    assert "commit_attribution" not in text
    assert "commit_attribution" not in parsed
    assert "commit_attribution" not in parsed.get("notice", {})
    assert parsed["notice"]["hide_rate_limit_model_nudge"] is True
    assert parsed["features"]["codex_git_commit"] is False
    assert parsed["features"]["other_flag"] is True
    assert parsed["model"] == "gpt-5"
    assert text.count("codex_git_commit") == 1
    assert text.count("[features]") == 1
    print(None)


def test_configure_codex_attribution_removes_top_level_commit_attribution(tmp_path):
    """Top-level deprecated commit_attribution entries are also removed cleanly.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'commit_attribution = ""\nmodel = "gpt-5"\n',
        encoding="utf-8",
    )

    mod.configure_codex_attribution(config_file)

    text = config_file.read_text(encoding="utf-8")
    parsed = tomllib.loads(text)
    assert "commit_attribution" not in text
    assert parsed["model"] == "gpt-5"
    assert parsed["features"]["codex_git_commit"] is False
    print(None)


def test_configure_codex_attribution_creates_features_table_when_absent(tmp_path):
    """A missing [features] table is created with the disabling flag.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text('model = "gpt-5"\n', encoding="utf-8")

    mod.configure_codex_attribution(config_file)

    text = config_file.read_text(encoding="utf-8")
    assert "[features]" in text
    assert "codex_git_commit = false" in text
    print(None)


def test_configure_vibe_attribution_disables_commit_signature(tmp_path):
    """Vibe attribution edits set top-level include_commit_signature = false idempotently.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / ".vibe" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'project_doc_max_bytes = 1048576\n'
        'theme = "tokyo-night"\n'
        'active_model = "mistral-large-4-0"\n\n'
        '[[models]]\n'
        'thinking = "high"\n'
        'alias = "mistral-large-4-0"\n',
        encoding="utf-8",
    )

    first = mod.configure_vibe_attribution(config_file)
    second = mod.configure_vibe_attribution(config_file)

    assert first == second
    parsed = tomllib.loads(config_file.read_text(encoding="utf-8"))
    assert parsed["include_commit_signature"] is False
    assert parsed["theme"] == "tokyo-night"
    assert parsed["models"] == [{"thinking": "high", "alias": "mistral-large-4-0"}]
    print(None)


def test_configure_vibe_attribution_replaces_existing_and_moves_table_scoped_key(tmp_path):
    """Vibe attribution edits replace true with false and lift stray table-scoped keys to root.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / ".vibe" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'theme = "tokyo-night"\n\n[[models]]\nalias = "mistral-large-4-0"\ninclude_commit_signature = true\n',
        encoding="utf-8",
    )

    mod.configure_vibe_attribution(config_file)

    text = config_file.read_text(encoding="utf-8")
    parsed = tomllib.loads(text)
    assert parsed["include_commit_signature"] is False
    assert "include_commit_signature" not in parsed["models"][0]
    assert text.count("include_commit_signature") == 1
    print(None)


def test_configure_vibe_attribution_creates_missing_config(tmp_path):
    """Vibe attribution edits create config.toml when absent.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / ".vibe" / "config.toml"

    mod.configure_vibe_attribution(config_file)

    parsed = tomllib.loads(config_file.read_text(encoding="utf-8"))
    assert parsed == {"include_commit_signature": False}
    print(None)


def test_configure_cursor_attribution_disables_commit_trailer(tmp_path):
    """Cursor commit attribution is disabled and its other settings survive.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / "cli-config.json"
    config_file.write_text(
        json.dumps({"version": 1, "attribution": {"attributeCommitsToAgent": True, "attributePRsToAgent": True}}),
        encoding="utf-8",
    )

    assert mod.main(["configure-cursor-attribution", str(config_file)]) == 0

    assert json.loads(config_file.read_text(encoding="utf-8")) == {
        "version": 1,
        "attribution": {"attributeCommitsToAgent": False, "attributePRsToAgent": True},
    }
    print(None)


def test_configure_cursor_attribution_backs_up_invalid_file(tmp_path):
    """An unreadable Cursor config is backed up before being rewritten.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    mod = load_module()
    config_file = tmp_path / "cli-config.json"
    config_file.write_text("{not valid json", encoding="utf-8")

    mod.configure_cursor_attribution(config_file)

    assert config_file.with_suffix(".json.invalid.bak").read_text(encoding="utf-8") == "{not valid json"
    settings = json.loads(config_file.read_text(encoding="utf-8"))
    assert settings["attribution"]["attributeCommitsToAgent"] is False
    print(None)
