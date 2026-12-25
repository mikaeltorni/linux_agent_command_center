"""Tests for Agent Command Center install-time config helpers."""

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest
from rust_tools import tool_path




def edit(command: str, *paths: Path, code: int = 0) -> None:
    """Run one installer config command.

    Parameters: command - edit name; paths - its files; code - expected exit code.
    Returns: None.
    """
    print(f"command={command} paths={paths} code={code}")
    done = subprocess.run([tool_path("acc-installer-config"), command, *paths], capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (code, ""), done.stderr
    print(None)


def test_configure_claude_notifications_removes_legacy_notify_and_preserves_hooks(tmp_path):
    """Claude notification wiring should remove retired hooks without duplication.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    settings_file = tmp_path / ".claude" / "settings.json"
    agents_script = tmp_path / ".claude" / "load-project-agents"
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

    edit("configure-claude-notifications", settings_file, agents_script)
    edit("configure-claude-notifications", settings_file, agents_script)

    settings = json.loads(settings_file.read_text(encoding="utf-8"))
    commands = [
        hook["command"]
        for entry in settings["hooks"]["SessionStart"]
        for hook in entry["hooks"]
    ]
    assert f"python3 {settings_file.parent / 'notify_agent.py'}" not in commands
    assert "echo keep" in commands
    assert commands.count(str(agents_script)) == 1
    print(None)


def test_configure_claude_attribution_disables_coauthor_and_keeps_keys(tmp_path):
    """Claude's co-author trailer is disabled while unrelated keys survive.

    Parameters: tmp_path - pytest temporary directory path.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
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

    edit("configure-claude-attribution", settings_file)
    edit("configure-claude-attribution", settings_file)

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
    settings_file = tmp_path / ".claude" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text("{not valid json", encoding="utf-8")

    edit("configure-claude-attribution", settings_file)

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
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'model = "gpt-5"\n\n[notice]\nhide_rate_limit_model_nudge = true\n\n'
        'commit_attribution = ""\n\n[features]\nother_flag = true\n',
        encoding="utf-8",
    )

    edit("configure-codex-attribution", config_file)
    first = config_file.read_text(encoding="utf-8")
    edit("configure-codex-attribution", config_file)
    second = config_file.read_text(encoding="utf-8")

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
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'commit_attribution = ""\nmodel = "gpt-5"\n',
        encoding="utf-8",
    )

    edit("configure-codex-attribution", config_file)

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
    config_file = tmp_path / ".codex" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text('model = "gpt-5"\n', encoding="utf-8")

    edit("configure-codex-attribution", config_file)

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

    edit("configure-vibe-attribution", config_file)
    first = config_file.read_text(encoding="utf-8")
    edit("configure-vibe-attribution", config_file)
    second = config_file.read_text(encoding="utf-8")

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
    config_file = tmp_path / ".vibe" / "config.toml"
    config_file.parent.mkdir()
    config_file.write_text(
        'theme = "tokyo-night"\n\n[[models]]\nalias = "mistral-large-4-0"\ninclude_commit_signature = true\n',
        encoding="utf-8",
    )

    edit("configure-vibe-attribution", config_file)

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
    config_file = tmp_path / ".vibe" / "config.toml"

    edit("configure-vibe-attribution", config_file)

    parsed = tomllib.loads(config_file.read_text(encoding="utf-8"))
    assert parsed == {"include_commit_signature": False}
    print(None)


def test_configure_cursor_attribution_disables_commit_trailer(tmp_path):
    """Cursor commit attribution is disabled and its other settings survive.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    config_file = tmp_path / "cli-config.json"
    config_file.write_text(
        json.dumps({"version": 1, "attribution": {"attributeCommitsToAgent": True, "attributePRsToAgent": True}}),
        encoding="utf-8",
    )

    edit("configure-cursor-attribution", config_file)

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
    config_file = tmp_path / "cli-config.json"
    config_file.write_text("{not valid json", encoding="utf-8")

    edit("configure-cursor-attribution", config_file)

    assert config_file.with_suffix(".json.invalid.bak").read_text(encoding="utf-8") == "{not valid json"
    settings = json.loads(config_file.read_text(encoding="utf-8"))
    assert settings["attribution"]["attributeCommitsToAgent"] is False
    print(None)


def test_unreadable_claude_settings_survive_the_notification_edit(tmp_path):
    """Wiring the session hook also backs up settings that are not JSON.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    settings = tmp_path / "settings.json"
    settings.write_text("{broken", encoding="utf-8")
    edit("configure-claude-notifications", settings, tmp_path / "load.py")
    assert (tmp_path / "settings.json.invalid.bak").read_text(encoding="utf-8") == "{broken"
    print(None)


def test_hook_upgrade_and_removal_keep_the_users_hooks(tmp_path):
    """The Python hook is replaced, and removal leaves a neighbouring hook.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    settings, hook = tmp_path / "settings.json", tmp_path / "load-project-agents"
    mine = {"type": "command", "command": "echo mine"}
    old = {"type": "command", "command": f"python3 {tmp_path}/load_project_agents.py"}
    before = {"hooks": {"SessionStart": [{"matcher": "", "hooks": [mine, old]}]}}
    settings.write_text(json.dumps(before), encoding="utf-8")
    edit("configure-claude-notifications", settings, hook)
    wired = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
    assert wired == [{"matcher": "", "hooks": [mine, {"type": "command", "command": str(hook)}]}]
    edit("remove-claude-notifications", settings, hook)
    after = json.loads(settings.read_text(encoding="utf-8"))
    assert after == {"hooks": {"SessionStart": [{"matcher": "", "hooks": [mine]}]}}
    print(None)


def test_commented_features_header_is_recognised(tmp_path):
    """A header with a comment still receives the key, once.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    config_file = tmp_path / "config.toml"
    config_file.write_text("[features] # mine\nother = true\n\n[tui]\nx = 1\n", encoding="utf-8")
    edit("configure-codex-attribution", config_file)
    parsed = tomllib.loads(config_file.read_text(encoding="utf-8"))
    assert parsed == {"features": {"other": True, "codex_git_commit": False}, "tui": {"x": 1}}
    print(None)


def test_symlink_and_permissions_are_kept(tmp_path):
    """A private config behind a symlink stays private and linked.

    Parameters: tmp_path - pytest temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    target = tmp_path / "dotfiles.toml"
    target.write_text('model = "x"\n', encoding="utf-8")
    target.chmod(0o600)
    link = tmp_path / "config.toml"
    link.symlink_to(target)
    edit("configure-vibe-attribution", link)
    assert link.is_symlink() and target.stat().st_mode & 0o777 == 0o600
    assert "include_commit_signature = false" in target.read_text(encoding="utf-8")
    print(None)


@pytest.mark.parametrize("command", ["", "unknown", "configure-claude-notifications"])
def test_wrong_arguments_exit_with_usage(tmp_path, command):
    """Unknown commands and missing files change nothing and exit with 2.

    Parameters: tmp_path - pytest temporary directory; command - invalid call.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} command={command}")
    edit(command, tmp_path / "file", code=2)
    assert not (tmp_path / "file").exists()
    print(None)
