"""Direct public checks for independent AFK card helper decisions."""

from pathlib import Path
from unittest.mock import Mock

import acc_afk_cards as cards


def test_focus_agent_argv_normalizes_note_id_and_uses_executable_fallback(monkeypatch):
    """Build focus commands only for rows with a nonblank note identity.

    Parameters: monkeypatch - isolated executable lookup fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setattr(cards.shutil, "which", lambda name: None)
    monkeypatch.setattr(cards.Path, "home", lambda: Path("/home/afk-test"))
    assert cards.focus_agent_argv({"note_id": "  note-1  "}) == [
        "/home/afk-test/.local/bin/acc-window-select", "--note-id", "note-1"
    ]
    assert cards.focus_agent_argv({"note_id": "\x1cnote\x1c"}) == [
        "/home/afk-test/.local/bin/acc-window-select", "--note-id", "note"
    ]
    lookup = Mock(side_effect=AssertionError("unexpected executable lookup"))
    monkeypatch.setattr(cards.shutil, "which", lookup)
    monkeypatch.setattr(cards.Path, "home", lookup)
    assert cards.focus_agent_argv({"note_id": "   "}) is None
    assert cards.focus_agent_argv({}) is None
    assert cards.focus_agent_argv(None) is None
    lookup.assert_not_called()
    monkeypatch.setattr(cards.shutil, "which", lambda name: "/usr/bin/acc-window-select")
    assert cards.focus_agent_argv({"note_id": "note-2"}) == [
        "/usr/bin/acc-window-select", "--note-id", "note-2"
    ]
    print(None)


def test_dashboard_provider_lines_preserve_order_activity_and_none_filtering(monkeypatch):
    """Select visible provider rows in display order with protected activity inputs.

    Parameters: monkeypatch - isolated phase, pool, and quota adapters.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    monkeypatch.setattr(cards, "run_phase_is_active", lambda phase: phase == "RUNNING")
    monkeypatch.setattr(cards, "antigravity_active_pools", lambda rows: {"gemini"})
    calls = []
    provider_rows = {
        "claude_code": ("CC", "#e89b79", []),
        "vibe": None,
        "antigravity": ("Antigravity", "#8ab4f8", []),
    }

    def fake_provider_line(status, provider, now, active):
        """Record one protected quota adapter call and return a fixture row.

        Parameters: status - quota document; provider - provider key; now - epoch; active - activity value.
        Returns: the original fixture row for the requested provider.
        """
        print(f"status=<redacted> provider={provider} now={now} active={active}")
        calls.append((provider, active))
        result = provider_rows[provider]
        print(result)
        return result

    monkeypatch.setattr(cards, "provider_limit_line", fake_provider_line, raising=False)
    rows = [
        ({"kind": "claude", "phase": "RUNNING"}, None),
        ({"kind": "vibe", "phase": "DONE"}, None),
        ({"kind": "antigravity", "phase": "RUNNING"}, None),
    ]
    result = cards.dashboard_provider_lines({}, rows, 123)
    assert result == [provider_rows["claude_code"], provider_rows["antigravity"]]
    assert result[0] is provider_rows["claude_code"]
    assert result[1] is provider_rows["antigravity"]
    assert calls == [
        ("claude_code", True),
        ("vibe", False),
        ("antigravity", {"gemini"}),
    ]
    monkeypatch.setattr(cards, "provider_limit_line", lambda *args: None)
    assert cards.dashboard_provider_lines({}, rows, 123) == []
    print(None)
