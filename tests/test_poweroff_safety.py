"""Static safety checks for Agent Command Center's deferred poweroff path.

These tests never invoke the tracker or a system action helper.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_tracker_routes_poweroff_through_installed_guard():
    """The runtime must not retain direct system poweroff fallbacks."""
    content = (ROOT / "scripts" / "codex-agent-tracker").read_text(encoding="utf-8")

    assert "safe-system-action" in content
    assert '["systemctl", "poweroff"]' not in content
    assert '["loginctl", "poweroff"]' not in content


def test_installer_deploys_guarded_system_action_helper():
    """A clean ACC install must deploy the framework-owned guard."""
    content = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert 'safe_system_action.sh' in content
    assert 'safe-system-action' in content
