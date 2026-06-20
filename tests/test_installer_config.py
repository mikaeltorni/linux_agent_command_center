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
