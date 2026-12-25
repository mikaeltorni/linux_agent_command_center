"""test_agent_status_publisher checks: rate_limit scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress, resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)


def test_codex_auto_continue_publishes_reset_countdown_without_note():
    """A visible queued resume keeps its own deadline and reaches the model row."""
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = datetime(2026, 9, 27, 10, 0, tzinfo=timezone.utc)
    registry = [{
        "id": "queued", "kind": "codex", "tmux_name": "acc-codex-queued",
        "summary": "Say hello", "launch_env": {"ACC_INSTANCE": "2"},
    }]
    pane = (
        "Personal usage limit reached (Auto-continue is enabled)\n"
        "Your turn will resume automatically.\n"
        "◦ Resuming in 4h 01m 42s • esc to interrupt\n"
    )
    activity_state = {}
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state=activity_state,
    )
    row = entries[0].as_dict(now=now)
    assert row["note_id"] == ""
    assert row["phase_reason"] == "auto-continue-reset"
    assert row["queued_reset_at"] == (now + timedelta(hours=4, minutes=1, seconds=42)).isoformat()
    agent = build_model_status_payload([row], registry, now=now)["providers"][0]["agents"][0]
    assert format_agent_phase_label(agent, now=now) == "-4:01:42"
    assert agent["queued_reset_at"] == row["queued_reset_at"]
    later = build_agent_status_entries(
        {"agents": {}}, registry, now=now + timedelta(seconds=30),
        capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
        tmux_session_starts=lambda: {}, rate_limit_status={},
        activity_state=activity_state,
    )[0]
    assert later.queued_reset_at == entries[0].queued_reset_at


def test_queued_reset_requires_visible_auto_continue():
    now = datetime(2026, 9, 27, tzinfo=timezone.utc)
    assert publisher.queued_reset_at("Resuming in 20m", now=now) is None
    assert publisher.queued_reset_at("Auto-continue is enabled\nResuming in 20m", now=now) == now + timedelta(minutes=20)


def test_codex_rate_limit_headsup_advances_terminal_activity_age():
    """A new Codex quota notice is pane output and refreshes the window age."""
    now = _now()
    state: dict = {}
    session = "acc-codex-idle"
    initial = "Agent finished the requested edit\n› \n"
    notice = (
        "⚠ Heads up, you have less than 25% of your weekly limit left. "
        "Run /status for a breakdown."
    )
    assert update_pane_activity(session, initial, now=now, state=state) is None
    assert update_pane_activity(
        session,
        f"Agent finished the requested edit\n{notice}\n› \n",
        now=now + timedelta(seconds=30),
        state=state,
    ) == now + timedelta(seconds=30)


def test_rate_limit_stops_the_timer_before_the_hook_finalizes(tmp_path):
    """A blocked account stops ticking even if Codex still paints a spinner.

    Parameters: tmp_path - injected test input.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    started = now - timedelta(minutes=5)
    agent = {
        "token": "codex-run", "kind": "codex", "feature_key": "fk",
        "codex_instance": "2", "active_turn": True,
        "active_started_at": started.isoformat(),
    }
    registry = [{
        "id": "session", "kind": "codex", "tmux_name": "acc-codex-run",
        "launch_env": {"ACC_FEATURE_KEY": "fk", "ACC_CODEX_INSTANCE": "2"},
    }]
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    history.observe("acc-codex-run", working=True, turn_started_at=started, now=started)

    row = build_agent_status_entries(
        {"agents": {"codex-run": agent}}, registry, now=now,
        capture_pane=lambda _: "• Working (5m · esc to interrupt)\n› \n",
        tmux_has_session=lambda _: True, work_history=history,
        activity_state={}, tmux_session_starts=lambda: {},
        rate_limit_status=status,
    )[0]

    assert row.phase == "RATE"
    assert row.phase_reason == "rate-limit-poller"
    assert row.run_started_at is None
    assert build_status_snapshot([row], now=now)["entries"][0]["run_active"] is False
    assert history.get("acc-codex-run").working_since is None
    print(None)


def test_rate_limit_poller_preserves_a_typed_console_draft():
    """A live unsent prompt stays visible when the account is rate-limited."""
    now = _now()
    registry = [{
        "id": "session",
        "kind": "codex",
        "tmux_name": "acc-codex-draft",
        "launch_env": {"ACC_CODEX_INSTANCE": "2"},
    }]
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}

    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "› continue the system lag investigation\n",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=status, activity_state={},
    )[0]

    assert (row.phase, row.phase_reason) == (PHASE_DRAFT, "typed-draft")
    assert row.run_started_at is None


@pytest.mark.parametrize(
    ("composer_line", "expected_phase"),
    [
        ("› Ask Codex to do anything", "RATE"),
        ("› x", PHASE_DRAFT),
        ("›  ", "RATE"),
    ],
)
def test_rate_limited_draft_starts_after_one_nonspace_character(
    composer_line, expected_phase
):
    """One real typed character activates DRAFT; empty composer chrome does not.

    Parameters: composer_line - injected test input; expected_phase - injected test input.
    Returns: None.
    """
    print(f"composer_line={composer_line} expected_phase={expected_phase}")
    now = _now()
    registry = [{
        "id": "session",
        "kind": "codex",
        "tmux_name": "acc-codex-draft",
        "launch_env": {"ACC_CODEX_INSTANCE": "2"},
    }]
    status = {"clis": {"codex": {"enabled": True, "instances": [
        {"id": 2, "selected": True, "windows": [{
            "label": "week", "used_percent": 100.0,
            "resets_at": now.timestamp() + 3600,
        }]},
    ]}}}

    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: f"{composer_line}\n",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=status, activity_state={},
    )[0]

    assert row.phase == expected_phase
    assert row.phase_reason == (
        "typed-draft" if expected_phase == PHASE_DRAFT else "rate-limit-poller"
    )
    print(None)


def test_provider_retry_pauses_runtime_accumulation_and_preserves_quota_countdown(tmp_path):
    """Exclude quota waits from a resumed run's console clock and daily aggregate.

    Parameters: tmp_path - isolated tracker state and provider snapshots.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from acc_daily_runtime import RuntimeLedger
    from acc_activity_stats import publish_activity_snapshot
    from agent_activity_age import run_timer_text

    now = datetime.now(timezone.utc).replace(microsecond=0)
    name = "acc-codex-quota-clock"
    rows = [{"id": name, "kind": "codex", "tmux_name": name,
             "launch_env": {"ACC_FEATURE_KEY": name}}]
    state = {"agents": {name: {
        "token": name, "kind": "codex", "feature_key": name, "active_turn": True,
        "active_started_at": now.isoformat(),
    }}}
    work = "• Working (8s • esc to interrupt)"
    rate = work + "\nError: API Error: 429 rate limit exceeded; retrying after a delay"
    queue = "Personal usage limit reached (Auto-continue is enabled)\n◦ Resuming in 10s • esc to interrupt"
    activity, ledger = {}, RuntimeLedger(tmp_path)
    cases = (
        (0, work, PHASE_RUNNING, "0:00"),
        (10, work, PHASE_RUNNING, "0:10"),
        (20, rate, "RATE", "0:20"),
        (30, None, "RATE", "0:20"),
        (40, queue, "RATE", "0:20"),
        (50, work, PHASE_RUNNING, "0:20"),
        (60, work, PHASE_RUNNING, "0:30"),
        (70, rate, "RATE", "0:40"),
    )
    for seconds, pane, phase, expect in cases:
        at = now + timedelta(seconds=seconds)
        if pane is None:
            activity = {}
        snapshot = publish_agent_status_tick(
            state, rows, now=at, capture_pane=lambda _: pane,
            tmux_has_session=lambda _: True, state_dir=tmp_path,
            apply_outlines=False, activity_state=activity, rate_limit_status={},
        )
        row = snapshot["by_tmux"][name]
        assert row["phase"] == phase, (seconds, row)
        ledger.observe(at.timestamp(), {"codex": 1} if row["run_active"] else {})
        if phase == "RATE":
            assert row["paused_elapsed_seconds"] == int(expect.rsplit(":", 1)[-1])
            if pane != queue:
                age = activity_ages_for_entries([row])[name]
                assert age.text(at.timestamp() + 400) == expect
            else:
                assert row["queued_reset_at"] == (at + timedelta(seconds=10)).isoformat()
                assert activity_ages_for_entries([row])[name].text(at.timestamp()) == "-0:10"
        else:
            origin = datetime.fromisoformat(row["run_started_at"]).timestamp()
            assert run_timer_text(int(origin), at.timestamp()) == expect
    payload = publish_activity_snapshot(
        tmp_path / "projects.json", tmp_path / "notes.conf",
        tmp_path / "tokens.json", tmp_path / "daily_activity.json",
    )
    assert sum(item["seconds"] for item in payload["daily"]["runtime"].values()) == 40
    print(None)


@pytest.mark.parametrize(
    "body_above_prompt",
    [
        (
            '● Agent "Resume Rust overhaul: shared installer framework" failed: '
            "Agent terminated early due to an API error: You've hit your 5-hour limit "
            "· resets 3:20am (Europe/Helsinki) (error type rate_limit, HTTP 429, "
            "request id req_011CiMJMnfWhifwsjZ1Hjgrz, model sent to the API: claude-opus-5-6)\n"
        ),
        (
            "  ⎿ \xa0You've hit your 5-hour limit · resets 3:20am (Europe/Helsinki)\n\n"
            "∷ Usage limit reached · set to continue automatically at 3:20am\n\n"
            "∷ Goal paused · usage limit reached · continues automatically when it resets\n"
        ),
        (
            "✻ Baked for 1m 43s · done 11:50 PM\n\n"
            '● Agent "Resume Rust overhaul: taskbar_monitor" failed: '
            "Agent terminated early due to an API error: You've hit your 5-hour limit "
            "· resets 3:20am (Europe/Helsinki) (error type rate_limit, HTTP 429)\n"
        ),
    ],
    ids=["subagents-run", "default-limit-screen", "subagents-after-prior-turn"],
)
def test_claude_usage_limit_auto_continue_publishes_reset_countdown(monkeypatch, body_above_prompt):
    """Claude's usage-limit auto-continue footer publishes a reset countdown instead of DRAFT.

    Parameters: monkeypatch - clock replacement; body_above_prompt - transcript lines above Claude's empty composer.
    Returns: None.
    """
    print(f"body_above_prompt={body_above_prompt!r}")
    from acc_model_status_bar import build_model_status_payload, format_agent_phase_label

    now = datetime(2026, 12, 24, 22, 2, tzinfo=timezone.utc)
    expected_reset = datetime(2026, 12, 25, 1, 20, tzinfo=timezone.utc)
    rule = "─" * 80
    pane = (
        f"{body_above_prompt}\n"
        f"{rule}\n"
        "❯\xa0\n"
        f"{rule}\n"
        "  ⚠ Usage limit reached · limit resets 3:20am\n"
        "    Continuing automatically at 3:20am · esc to cancel · /usage-credits to continue now\n"
        "  Opus 5.6 · low | 110.8k/1.0M (28%) | +0/-0 | $35.34          ◎ /goal paused\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
    )
    assert not live_text_box_has_draft(pane)

    registry = [{
        "id": "claude-limit", "kind": "claude", "tmux_name": "acc-claude-limit",
        "summary": "Convert repos to Rust", "launch_env": {},
    }]
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now, capture_pane=lambda _: pane,
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state={},
    )
    row = entries[0].as_dict(now=now)
    assert row["phase"] == "RATE"
    assert row["phase_reason"] == "auto-continue-reset"
    assert row["queued_reset_at"] == expected_reset.isoformat()
    # The banner compares the reset with the real clock, so hold it before the reset.
    monkeypatch.setattr("agent_activity_age.time.time", now.timestamp)
    banner = activity_ages_for_entries([row])["acc-claude-limit"]
    assert banner.waiting_reset is True
    assert banner.text(now.timestamp()) == "-3:18:00"
    agent = build_model_status_payload([row], registry, now=now)["providers"][0]["agents"][0]
    assert format_agent_phase_label(agent, now=now) == "-3:18:00"
    print(None)


def test_claude_usage_limit_footer_preserves_real_draft_and_default_display():
    """Real drafts, finished turns, and active Claude turns keep their default phases.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 12, 24, 22, 2, tzinfo=timezone.utc)
    rule = "─" * 80
    draft_with_limit = (
        f"{rule}\n"
        "❯\xa0check this later\n"
        f"{rule}\n"
        "  ⚠ Usage limit reached · limit resets 3:20am\n"
        "    Continuing automatically at 3:20am · esc to cancel · /usage-credits to continue now\n"
        "  Opus 5.6 · low | 110.8k/1.0M (28%) | +0/-0 | $35.34          ◎ /goal paused\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
    )
    assert live_text_box_draft_text(draft_with_limit) == "check this later"

    historical_subagent_error = (
        "✻ Baked for 1m 43s · done 5:50 PM\n\n"
        '● Agent "Agents status bar to Rust" failed: Agent terminated early due to an API '
        "error: You've hit your 5-hour limit · resets 8:30pm (Europe/Helsinki) "
        "(error type rate_limit, HTTP 429)\n\n"
        f"{rule}\n"
        "❯\xa0\n"
        f"{rule}\n"
        "  Opus 5.6 · medium | 97.9k/1.0M (10%) | +0/-0 | $7.34     ◎ /goal active (3h)\n"
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n"
    )
    panes = {
        "acc-claude-draft": draft_with_limit,
        "acc-claude-done": historical_subagent_error,
        "acc-claude-run": _claude_working_pane("✻ Working… (52s · ↓ 1.0k tokens)"),
    }
    registry = [
        {"id": name, "kind": "claude", "tmux_name": name, "launch_env": {}}
        for name in panes
    ]
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now, capture_pane=lambda name: panes[name],
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status={}, activity_state={},
    )
    by_tmux = {entry.tmux_name: entry for entry in entries}
    assert by_tmux["acc-claude-draft"].phase == PHASE_DRAFT
    assert by_tmux["acc-claude-done"].phase == PHASE_DONE
    assert by_tmux["acc-claude-done"].queued_reset_at is None
    assert by_tmux["acc-claude-run"].phase == PHASE_RUNNING
    print(None)
