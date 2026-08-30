"""Tests for the shared rate-limit countdown consumed by agent terminals."""

from __future__ import annotations

import rate_limit_timer as R


def _status(cli: str, windows: list[dict], *, enabled: bool = True) -> dict:
    """Build a poller status document holding one CLI's windows."""
    return {"clis": {cli: {"enabled": enabled, "windows": windows}}}


NOW = 1_000_000.0


def test_timer_is_hidden_while_budget_remains():
    """A harness with quota left shows no banner at all."""
    status = _status(
        "codex",
        [
            {"label": "5h", "used_percent": 6.0, "resets_at": NOW + 3600},
            {"label": "week", "used_percent": 18.0, "resets_at": NOW + 90000},
        ],
    )
    assert R.timer_for_kind("codex", status=status, now=NOW) is None


def test_timer_appears_only_once_a_window_is_exhausted():
    """At 100% used the banner turns on and counts down to that window's reset."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 7200}],
    )
    timer = R.timer_for_kind("grok", status=status, now=NOW)
    assert timer is not None
    assert timer.exhausted is True
    assert timer.percent_left == 0
    assert timer.label == "week"
    assert timer.deadline == int(NOW + 7200)
    assert "RATE LIMITED" in timer.prefix


def test_exhausted_window_wins_over_a_sooner_healthy_reset():
    """The blocking limit is shown even when another window resets sooner."""
    status = _status(
        "claude_code",
        [
            {"label": "5h", "used_percent": 40.0, "resets_at": NOW + 600},
            {"label": "week", "used_percent": 100.0, "resets_at": NOW + 90000},
        ],
    )
    timer = R.timer_for_kind("claude", status=status, now=NOW)
    assert timer is not None
    assert timer.label == "week"


def test_rolled_over_exhausted_window_shows_nothing():
    """A reset already in the past means the window refilled — no banner."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW - 5}],
    )
    assert R.timer_for_kind("grok", status=status, now=NOW) is None


def test_kinds_without_a_rate_limit_surface_never_show_a_banner():
    """Local/API harnesses have no poller entry and stay clean."""
    status = _status(
        "codex",
        [{"label": "5h", "used_percent": 100.0, "resets_at": NOW + 60}],
    )
    for kind in ("qwen", "nvidia", "cline", ""):
        assert R.timer_for_kind(kind, status=status, now=NOW) is None


def test_disabled_cli_shows_nothing_even_when_exhausted():
    """A CLI the poller reports as disabled must not paint a banner."""
    status = _status(
        "codex",
        [{"label": "5h", "used_percent": 100.0, "resets_at": NOW + 60}],
        enabled=False,
    )
    assert R.timer_for_kind("codex", status=status, now=NOW) is None


def test_timers_for_entries_only_maps_rate_limited_agents():
    """Only blocked agents get an entry, keyed by their outline note id."""
    status = _status(
        "grok",
        [{"label": "week", "used_percent": 100.0, "resets_at": NOW + 60}],
    )
    entries = [
        {"note_id": "n-grok", "kind": "grok"},
        {"note_id": "n-codex", "kind": "codex"},
    ]
    timers = R.timers_for_entries(entries, status=status, now=NOW)
    assert set(timers) == {"n-grok"}


def test_timer_text_ticks_down_between_renders():
    """The helper's local re-render shrinks the countdown as time passes."""
    early = R.timer_text("RATE LIMITED · weekly reset", int(NOW + 7200), NOW)
    later = R.timer_text("RATE LIMITED · weekly reset", int(NOW + 7200), NOW + 3600)
    assert early != later
    assert early.startswith("RATE LIMITED · weekly reset")
