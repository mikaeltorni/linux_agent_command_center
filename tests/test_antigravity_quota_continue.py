"""Tests for Antigravity quota countdown timer and auto-continue across reboots."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import antigravity_quota_continue as ag_quota
import rate_limit_timer
import tracker_sessions


IDLE_QUOTA_PANE = """
⚠ Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 59m41s.
Error ID: 893165d0-5cee-4d95-a8c0-c5ad4e0dbb0f-141

────────────────────────────────────────────────────────────────────
> Accept-edits mode: file edits auto-approved (shift+tab to cycle)
────────────────────────────────────────────────────────────────────
? for shortcuts                         accept-edits · Gemini Neon · high
""".strip()

IDLE_CLEAN_PANE = """
────────────────────────────────────────────────────────────────────
> Accept-edits mode: file edits auto-approved (shift+tab to cycle)
────────────────────────────────────────────────────────────────────
? for shortcuts                         accept-edits · Gemini Neon · high
""".strip()

DRAFT_PANE = """
────────────────────────────────────────────────────────────────────
> keep working on the draft
────────────────────────────────────────────────────────────────────
? for shortcuts                         accept-edits · Gemini Neon · high
""".strip()


@pytest.mark.parametrize("text,expected_seconds,expected_error", [
    (IDLE_QUOTA_PANE, 59 * 60 + 41, "893165d0-5cee-4d95-a8c0-c5ad4e0dbb0f-141"),
    ("⚠ Individual quota reached. Resets in 1h2m3s.\nError ID: e-2", 3723, "e-2"),
    ("⚠ Individual quota reached. Resets in 45s.", 45, ""),
    ("All tasks completed cleanly.", None, ""),
])
def test_parse_antigravity_quota_reset(text: str, expected_seconds: int | None, expected_error: str) -> None:
    """Parse Antigravity quota exhaustion countdown durations and optional error IDs.

    Parameters: text - captured terminal pane; expected_seconds - parsed reset seconds or None;
        expected_error - parsed Error ID or empty string.
    Returns: None.
    """
    print(f"text=<redacted> expected_seconds={expected_seconds} expected_error={expected_error}")
    parsed = ag_quota.parse_quota_reset(text)
    if expected_seconds is None:
        assert parsed is None
    else:
        assert parsed == (expected_seconds, expected_error)
    print(None)


def test_antigravity_quota_countdown_banner_and_persistence_across_reboot(tmp_path: Path, monkeypatch) -> None:
    """Persist reset deadline without drifting and render a retry countdown banner across reboots.

    Parameters: tmp_path - isolated state directory; monkeypatch - env isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE", raising=False)
    reg = {"id": "sess-ag-1", "kind": "antigravity", "tmux_name": "acc-antigravity-sess1"}
    t0 = datetime.fromtimestamp(1000, timezone.utc)
    reset1 = ag_quota.antigravity_queued_reset_at(
        reg, IDLE_QUOTA_PANE, now=t0, state_dir=tmp_path, turn_active=False,
    )
    assert reset1 == datetime.fromtimestamp(1000 + 59 * 60 + 41, timezone.utc)

    # Simulate reboot / scrollback cleared 100s later: persisted deadline must not drift.
    t1 = datetime.fromtimestamp(1100, timezone.utc)
    reset2 = ag_quota.antigravity_queued_reset_at(
        reg, IDLE_CLEAN_PANE, now=t1, state_dir=tmp_path, turn_active=False,
    )
    assert reset2 == reset1

    entry = {
        "kind": "antigravity",
        "tmux_name": "acc-antigravity-sess1",
        "phase": "RATE",
        "phase_reason": "auto-continue-reset",
        "queued_reset_at": reset2.isoformat(),
        "provider_exhausted": True,
    }
    banners = rate_limit_timer.terminal_banners_for_entries([entry], status={}, now=1100.0)
    banner = banners["acc-antigravity-sess1"]
    assert banner.prefix == "AG1 · retry"
    assert banner.deadline == int(reset1.timestamp())
    assert banner.limited is True
    print(None)


def test_antigravity_quota_auto_continue_fires_once_and_respects_guards(tmp_path: Path, monkeypatch) -> None:
    """Send continuation once after reset only to an idle empty pane and honor opt-out.

    Parameters: tmp_path - isolated state directory; monkeypatch - tmux and env mocks.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE", raising=False)
    reg = {"id": "sess-ag-2", "kind": "antigravity", "tmux_name": "acc-antigravity-sess2"}
    t0 = datetime.fromtimestamp(2000, timezone.utc)
    reset = ag_quota.antigravity_queued_reset_at(
        reg, IDLE_QUOTA_PANE, now=t0, state_dir=tmp_path, turn_active=False,
    )
    assert reset is not None
    due = int(reset.timestamp())

    sent_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        ag_quota, "_send_continuation",
        lambda name, prompt: sent_calls.append((name, prompt)) or True,
    )
    entry = SimpleNamespace(
        kind="antigravity", tmux_name="acc-antigravity-sess2", phase="WAITING",
    )

    # Before deadline: must not send.
    assert ag_quota.continue_due_antigravity_sessions(
        [entry], [reg], now=datetime.fromtimestamp(due - 1, timezone.utc),
        state_dir=tmp_path, capture_pane=lambda _: IDLE_CLEAN_PANE,
    ) == []
    assert sent_calls == []

    # After deadline, but user has a typed draft: must not send.
    assert ag_quota.continue_due_antigravity_sessions(
        [entry], [reg], now=datetime.fromtimestamp(due + 2, timezone.utc),
        state_dir=tmp_path, capture_pane=lambda _: DRAFT_PANE,
    ) == []
    assert sent_calls == []

    # After deadline, idle empty composer: sends once.
    continued = ag_quota.continue_due_antigravity_sessions(
        [entry], [reg], now=datetime.fromtimestamp(due + 3, timezone.utc),
        state_dir=tmp_path, capture_pane=lambda _: IDLE_CLEAN_PANE,
    )
    assert continued == ["acc-antigravity-sess2"]
    assert sent_calls == [("acc-antigravity-sess2", tracker_sessions.BOOT_CONTINUATION_PROMPT)]

    # Same Error ID still visible in scrollback: must not re-arm or re-send.
    assert ag_quota.antigravity_queued_reset_at(
        reg, IDLE_QUOTA_PANE, now=datetime.fromtimestamp(due + 10, timezone.utc),
        state_dir=tmp_path, turn_active=False,
    ) is None
    assert ag_quota.continue_due_antigravity_sessions(
        [entry], [reg], now=datetime.fromtimestamp(due + 10, timezone.utc),
        state_dir=tmp_path, capture_pane=lambda _: IDLE_QUOTA_PANE,
    ) == []
    assert len(sent_calls) == 1

    # Opt-out disables detection and continuation.
    monkeypatch.setenv("ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE", "0")
    reg3 = {"id": "sess-ag-3", "kind": "antigravity", "tmux_name": "acc-antigravity-sess3"}
    assert ag_quota.antigravity_queued_reset_at(
        reg3, IDLE_QUOTA_PANE, now=t0, state_dir=tmp_path, turn_active=False,
    ) is None
    print(None)


def test_antigravity_quota_wait_clears_when_turn_resumes_manually(tmp_path: Path, monkeypatch) -> None:
    """Clear a pending quota wait when the user starts a new turn before the reset.

    Parameters: tmp_path - isolated state directory; monkeypatch - env isolation.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.delenv("ACC_ANTIGRAVITY_QUOTA_AUTOCONTINUE", raising=False)
    reg = {"id": "sess-ag-4", "kind": "antigravity", "tmux_name": "acc-antigravity-sess4"}
    t0 = datetime.fromtimestamp(3000, timezone.utc)
    assert ag_quota.antigravity_queued_reset_at(
        reg, IDLE_QUOTA_PANE, now=t0, state_dir=tmp_path, turn_active=False,
    ) is not None
    assert ag_quota.antigravity_queued_reset_at(
        reg, IDLE_CLEAN_PANE, now=datetime.fromtimestamp(3010, timezone.utc),
        state_dir=tmp_path, turn_active=True,
    ) is None
    assert ag_quota.antigravity_queued_reset_at(
        reg, IDLE_CLEAN_PANE, now=datetime.fromtimestamp(3020, timezone.utc),
        state_dir=tmp_path, turn_active=False,
    ) is None
    print(None)
