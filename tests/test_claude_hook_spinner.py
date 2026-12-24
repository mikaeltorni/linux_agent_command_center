"""Claude turns must stay RUNNING while the spinner shows a status before its timer."""

import pytest

from agent_phase_resolve import pane_completed_footer, pane_turn_in_progress

RULE = "─" * 80
IDLE_MODE = "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← for agents"
BUSY_MODE = "  ⏵⏵ bypass permissions on · 1 shell · esc to interrupt · ↓ to manage"
FINISHED = "✻ Cooked for 3m 56s · done 1:37 AM"


def screen(body: str, mode: str, draft: str = "") -> str:
    """Build a Claude screen around its live input box.

    Parameters: body - transcript and spinner; mode - bottom mode line; draft - composer text.
    Returns: captured terminal text.
    """
    print(f"body={body} mode={mode} draft={draft}")
    result = f"{body}\n\n{RULE}\n❯ {draft}\n{RULE}\n  Opus 5.6 · high | $2.01\n{mode}\n"
    print(result)
    return result


@pytest.mark.parametrize("body, mode", [
    ("● Skedaddling… (running PostToolUse hook · 5m 0s · ↓ 22.4k tokens)", IDLE_MODE),
    ("✻ Improvising… (running stop hooks… 1/2 · 42s)", IDLE_MODE),
    ("✻ Skedaddling…", BUSY_MODE),
    (f"{FINISHED}\n\n❯ next task\n\n● Reading", BUSY_MODE),
], ids=["tool-hook", "stop-hook", "no-timer", "older-finish"])
def test_busy_claude_screen_is_in_progress(body, mode):
    """Recognize each working screen and ignore an older finish line.

    Parameters: body - transcript and spinner; mode - bottom mode line.
    Returns: None.
    """
    print(f"body={body} mode={mode}")
    pane = screen(body, mode)
    assert pane_turn_in_progress(pane) is True
    assert pane_completed_footer(pane) == ""
    print(None)


@pytest.mark.parametrize("body, draft", [
    (FINISHED, ""),
    (f"● The mode line read:\n{BUSY_MODE}", ""),
    ("● Nothing left to do.", BUSY_MODE.strip()),
    ("● Waiting… (see the notes from 5m ago)", ""),
], ids=["finished", "quoted-mode", "draft-mode", "prose"])
def test_idle_claude_screen_is_not_in_progress(body, draft):
    """Keep finished turns, quoted mode lines, drafts and prose from reading as work.

    Parameters: body - transcript text; draft - composer text.
    Returns: None.
    """
    print(f"body={body} draft={draft}")
    assert pane_turn_in_progress(screen(body, IDLE_MODE, draft)) is False
    print(None)
