"""Public publisher regressions for provider blocks and expired waits."""
from datetime import datetime, timedelta, timezone

import pytest
from agent_status_publisher import build_agent_status_entries


@pytest.mark.parametrize("pane,agent,expected", [
    ("The selected model is at capacity\n› \n", {}, "RATE"),
    ("■ unexpected status 429 Too Many Requests\n› \n", {}, "RATE"),
    ("■ API Error: 503 service unavailable\n› \n", {}, "RATE"),
    ("API Error: 429 Too Many Requests\n› \n", {}, "RATE"),
    ("› \n", {"run_phase": "STOPPED"}, "STOPPED"),
    ("Conversation interrupted\n› \n", {}, "INTERRUPTED"),
    ("› investigate API error 503\n", {}, "DRAFT"),
    ("• Discussed an API error 503\n› \n", {}, "DONE"),
])
def test_provider_phase(pane, agent, expected):
    """Distinguish real provider blocks from ordinary terminal states.

    Parameters: pane - terminal capture; agent - tracker record; expected - required phase.
    Returns: None.
    """
    print(f"pane={pane} agent={agent} expected={expected}")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    # Seed a previously accepted task so prose rejection is not INIT startup.
    record = {"kind": "codex", "feature_key": "fk",
              "active_started_at": (now - timedelta(minutes=1)).isoformat(), **agent}
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test",
             "launch_env": {"CODEX_AGENT_FEATURE_KEY": "fk"}}]
    entry = build_agent_status_entries(
        {"agents": {"test": record}}, rows, now=now,
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status={}, activity_state={},
        inactive_done_seconds=0,
    )[0]
    assert entry.phase == expected
    print(None)


def test_frozen_reset_expires():
    """Expire the earliest countdown despite unchanged detached pane text.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test"}]
    pane = "Personal usage limit reached (Auto-continue is enabled)\nResuming in 10s\n"
    activity = {}
    for seconds, expected in ((0, "RATE"), (9, "RATE"), (10, "DONE"), (60, "DONE")):
        entry = build_agent_status_entries(
            {"agents": {}}, rows, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, rate_limit_status={}, activity_state=activity,
        )[0]
        assert entry.phase == expected
        if seconds >= 10:
            assert entry.queued_reset_at is None
    print(None)


def test_account_reset_clears_rate():
    """Release RATE when the account window reaches its reset deadline.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, tzinfo=timezone.utc)
    rows = [{"id": "test", "kind": "codex", "tmux_name": "acc-test"}]
    status = {"clis": {"codex": {"windows": [{"label": "5h", "used_percent": 100,
                                               "resets_at": now.timestamp() + 10}]}}}
    activity = {}
    for seconds, expected in ((0, "RATE"), (10, "DONE"), (60, "DONE")):
        entry = build_agent_status_entries(
            {"agents": {}}, rows, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: "Selected model is at capacity\n› \n", tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, rate_limit_status=status, activity_state=activity,
            inactive_done_seconds=0,
        )[0]
        assert entry.phase == expected
    print(None)


def test_rate_outline_color():
    """Give RATE a unique border even when account-level limits apply.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from kitty_outline import AGENT_PHASE_BADGE_COLORS, resolve_outline_color
    expected = (244, 114, 182)
    assert AGENT_PHASE_BADGE_COLORS["RATE"] == "f472b6"
    assert list(AGENT_PHASE_BADGE_COLORS.values()).count("f472b6") == 1
    for limited in (False, True):
        assert resolve_outline_color(None, "RATE", rate_limited=limited).rgb == expected
    print(None)
