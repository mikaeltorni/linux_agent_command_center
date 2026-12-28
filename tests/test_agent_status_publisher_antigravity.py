"""test_agent_status_publisher checks: antigravity scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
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


def test_antigravity_exhausted_model_pool_shows_rate_limited():
    """An Antigravity session on an exhausted Claude/GPT pool classifies as RATE.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    from acc_model_status_bar import build_model_status_payload

    now = _now()
    registry = [{
        "id": "ag1", "kind": "antigravity", "tmux_name": "acc-antig0",
        "observed_model": "claude-opus-5-5-medium",
        "launch_env": {"ACC_MODEL_NAME": "Claude Opus 5.5"},
    }]
    status = _antigravity_pools_quota(now.timestamp())
    entries = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=status, activity_state={},
    )
    row = entries[0]
    assert row.phase == "RATE"
    assert row.phase_reason == "rate-limit-poller"
    agent = build_model_status_payload([row.as_dict(now=now)], registry, now=now)["providers"][0]["agents"][0]
    assert agent["phase"] == "RATE"
    assert agent["kind"] == "antigravity"
    print(None)


def test_antigravity_gemini_model_keeps_generic_window_budget():
    """A Gemini Antigravity session is not blocked by the Claude/GPT pool.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = _now()
    registry = [{
        "id": "ag2", "kind": "antigravity", "tmux_name": "acc-antig1",
        "observed_model": "gemini-3-pro",
        "launch_env": {"ACC_MODEL_NAME": "Gemini 3 Pro"},
    }]
    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=_antigravity_pools_quota(now.timestamp()), activity_state={},
    )[0]
    assert row.phase != "RATE"
    print(None)


def test_antigravity_rate_limit_uses_launch_env_model_without_observed():
    """The launch-time model label scopes the pool when no model was observed.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = _now()
    registry = [{
        "id": "ag3", "kind": "antigravity", "tmux_name": "acc-antig2",
        "launch_env": {"ACC_MODEL_NAME": "Claude Opus 5.5"},
    }]
    row = build_agent_status_entries(
        {"agents": {}}, registry, now=now,
        capture_pane=lambda _: "",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
        rate_limit_status=_antigravity_pools_quota(now.timestamp()), activity_state={},
    )[0]
    assert (row.phase, row.phase_reason) == ("RATE", "rate-limit-poller")
    print(None)


def test_antigravity_rate_limited_reaches_banner_and_tile_payload(tmp_path, monkeypatch):
    """One tick publishes RATE to the tile payload and a limited AG banner.

    Parameters: tmp_path - isolated tracker directory; monkeypatch - dependency overrides.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    import time as time_module

    now = _now()
    name = "acc-antig0"
    # The banner path reads the wall clock, so count its deadlines from now too.
    wall = time_module.time()
    pool_reset = int(wall) + 12_000
    registry = [{
        "id": "ag1", "kind": "antigravity", "tmux_name": name,
        "observed_model": "claude-opus-5-5-medium",
        "launch_env": {"ACC_MODEL_NAME": "Claude Opus 5.5"},
    }]
    syncer = MagicMock()
    history = tmp_path / "agent_work_history.json"
    quota = _antigravity_pools_quota(wall)
    quota["clis"]["antigravity"]["windows"][2]["resets_at"] = pool_reset
    snapshot = publish_agent_status_tick(
        {"agents": {}}, registry, now=now, state_dir=tmp_path, activity_state={},
        tmux_has_session=lambda _: True, capture_pane=lambda _: "",
        outline_sync=syncer,
        rate_limit_status=quota, harness_rates=[],
    )
    assert snapshot["by_tmux"][name]["phase"] == "RATE"
    assert snapshot["by_tmux"][name]["phase_reason"] == "rate-limit-poller"
    banners = syncer.sync.call_args.kwargs["rate_limit_timers"]
    assert banners[name].limited is True
    assert banners[name].deadline == pool_reset
    payload = json.loads((tmp_path / "model_status_bar.json").read_text(encoding="utf-8"))
    agent = payload["providers"][0]["agents"][0]
    assert (agent["phase"], agent["kind"], agent["tmux_name"]) == ("RATE", "antigravity", name)
    assert agent["model"] == "Claude Opus 5.5"
    print(None)


def test_antigravity_live_pool_follows_footer_through_redraw_and_switch(tmp_path, monkeypatch):
    """Use the selected Antigravity pool for every consumer of a status tick.

    Parameters: tmp_path - isolated tracker root; monkeypatch - replace external effects.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import tracker_sessions

    monkeypatch.setattr(publisher, "remember_finished_cli_windows", MagicMock())
    monkeypatch.setattr(publisher, "list_acc_tmux_session_starts", lambda: {})
    monkeypatch.setattr(publisher, "announce_finished_transition", MagicMock())
    transfer = MagicMock(return_value=MagicMock(returncode=0))
    monkeypatch.setattr(publisher.codex_failover, "run_transfer_command", transfer)
    name = "acc-antigravity-switch"
    opus, neon, sonnet = "Claude Opus 5.5", "Gemini 4 Neon", "Claude Sonnet 5.5"
    session = tracker_sessions.record_session(
        kind="antigravity", tmux_name=name, root=tmp_path, project_path=str(tmp_path),
        project_name="test", summary="quota", launch_env={"ACC_MODEL_NAME": opus, "ACC_FEATURE_KEY": "ag"},
    )
    now = datetime.now(timezone.utc)
    quota = _antigravity_pools_quota(now.timestamp())
    ag = quota["clis"]["antigravity"]
    ag.update(available=True, failover_target="CX1")
    deadline = int(now.timestamp()) + 486_000
    ag["windows"][2].update(used_percent=43, resets_at=None)
    ag["windows"][3].update(used_percent=100, resets_at=deadline)
    quota["clis"]["codex"] = {"enabled": True, "instances": [
        {"id": 1, "authenticated": True, "available": True, "windows": [
            {"label": "5h", "used_percent": 10, "resets_at": deadline},
        ]},
    ]}
    syncer = MagicMock()
    activity = {}
    tracker = {"agents": {"ag": {"kind": "antigravity", "token": "ag", "feature_key": "ag"}}}
    native = MagicMock(return_value={"state": "working"})
    monkeypatch.setattr(publisher, "read_launch_status", native)
    for pane, expected, blocked in [
        ("? for shortcuts               accept-edits · Gemini 4 Neon · medium\n", neon, False),
        (None, neon, False),
        ("? for shortcuts    accept-edits · Claude Opus 5.5 · high\n> draft", neon, False),
        ("? for shortcuts    accept-edits · Claude Sonnet 5.5 · low", sonnet, True),
        ("? for shortcuts    accept-edits · Gemini 4 Neon · medium", neon, False),
    ]:
        transfer.reset_mock()
        snapshot = publish_agent_status_tick(
            tracker, [session], now=now, state_dir=tmp_path, activity_state=activity,
            tmux_has_session=lambda _: True, capture_pane=lambda _: pane,
            outline_sync=syncer, rate_limit_status=quota, harness_rates=[],
        )
        row = snapshot["by_tmux"][name]
        banner = syncer.sync.call_args.kwargs["rate_limit_timers"][name]
        tile = json.loads((tmp_path / "model_status_bar.json").read_text())["providers"][0]["agents"][0]
        assert (row["phase"] == "RATE") is blocked, pane
        assert row.get("rate_speech_deadline") == (deadline if blocked else None), pane
        assert row["queued_reset_at"] == (
            datetime.fromtimestamp(deadline, timezone.utc).isoformat() if blocked else ""
        ), pane
        assert (banner.limited, banner.deadline) == (blocked, deadline if blocked else 0), pane
        assert (tile["model"], tile["phase"]) == (expected, row["phase"]), pane
        assert transfer.call_count == int(blocked), pane
        assert "observed_model" not in session and session["launch_env"]["ACC_MODEL_NAME"] == opus
    native.return_value = {"state": "idle"}
    transfer.reset_mock()
    publish_agent_status_tick(
        tracker, [session], now=now, state_dir=tmp_path, activity_state=activity,
        tmux_has_session=lambda _: True, capture_pane=lambda _: "? for shortcuts    accept-edits · Claude Sonnet 5.5 · low",
        outline_sync=syncer, rate_limit_status=quota, harness_rates=[],
    )
    transfer.assert_not_called()
    print(None)


def test_antigravity_live_pool_is_per_session_and_ignores_model_mentions():
    """Scope observations to one terminal and honor genuine Gemini exhaustion.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime.now(timezone.utc)
    quota = _antigravity_pools_quota(now.timestamp())
    windows = quota["clis"]["antigravity"]["windows"]
    windows[0]["used_percent"] = 100
    windows[2]["used_percent"] = 15
    sessions = [
        {"id": "one", "tmux_name": "acc-antigravity-one", "kind": "antigravity",
         "observed_model": "gemini-4-neon-medium"},
        {"id": "two", "tmux_name": "acc-antigravity-two", "kind": "antigravity",
         "observed_model": "claude-opus-5-5-medium"},
    ]
    panes = {
        "acc-antigravity-one": "accept-edits · Claude Opus 5.5 · medium",
        "acc-antigravity-two": "? for shortcuts    accept-edits · Gemini 4 Hydrogen · low",
    }
    activity = {}
    for step, expected in [("selected", {"two"}), ("replacement", {"one", "two"})]:
        if step == "replacement":
            sessions[0]["id"] = "fresh"
            panes["acc-antigravity-one"] = "Example · Claude Opus 5.5 · medium"
            panes["acc-antigravity-two"] = "? for shortcuts    accept-edits · unknown · medium"
        entries = build_agent_status_entries(
            {"agents": {}}, sessions, now=now, activity_state=activity,
            capture_pane=panes.get, tmux_has_session=lambda _: True, tmux_session_starts=lambda: {},
            rate_limit_status=quota,
        )
        assert len(entries) == 2, step
        assert {row.tmux_name.removeprefix("acc-antigravity-") for row in entries
                if row.phase == "RATE"} == expected, step
    print(None)


def test_agent_status_entry_as_dict_publishes_active_subagents_only_when_running():
    """Publish active_subagents in AgentStatusEntry.as_dict only while running and positive.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = _now()
    running = AgentStatusEntry(key="a", phase=PHASE_RUNNING, last_activity_at=now, active_subagents=2)
    assert running.as_dict(now=now)["active_subagents"] == 2
    zero = AgentStatusEntry(key="b", phase=PHASE_RUNNING, last_activity_at=now, active_subagents=0)
    assert "active_subagents" not in zero.as_dict(now=now)
    done = AgentStatusEntry(key="c", phase=PHASE_DONE, last_activity_at=now, active_subagents=2)
    assert "active_subagents" not in done.as_dict(now=now)
    print(None)


def test_terminal_entry_combines_workflow_and_pane_subagents_without_double_counting(tmp_path, monkeypatch):
    """Combine workflow and Antigravity pane subagents with max() while running and zero when idle.

    Parameters: tmp_path - isolated workflow plan directory; monkeypatch - native status stub.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    plan = tmp_path / "tmp" / "workflow" / "ag-sub.md"
    agents_dir = plan.with_suffix(".agents")
    agents_dir.mkdir(parents=True)
    plan.write_text(
        "## Tasks\n"
        "| Order | Task | Status | Details |\n| --- | --- | --- | --- |\n"
        "| 1 | Investigate | complete | ok |\n| 2 | Plan | complete | ok |\n"
        "| 3 | Write code | in_progress | delegating |\n\n"
        "## Microsteps\n"
        "| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | Write code | repo/a | 3.6 | Resolver for a | pending | - |\n"
        "| 2 | Write code | repo/b | 3.6 | Resolver for b | pending | - |\n",
        encoding="utf-8",
    )
    (agents_dir / "S1-a.md").write_text(
        "## Microsteps\n"
        "| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | Write code | repo/a | 3.2 | Code | in_progress | - |\n"
        "| 2 | Write code | repo/a | 3.6 | Resolver | skipped | parent |\n",
        encoding="utf-8",
    )
    (agents_dir / "S2-b.md").write_text(
        "## Microsteps\n"
        "| Step | Phase | Feature | Stage | Action | Status | Evidence |\n| --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | Write code | repo/b | 3.2 | Code | in_progress | - |\n"
        "| 2 | Write code | repo/b | 3.6 | Resolver | skipped | parent |\n",
        encoding="utf-8",
    )
    session = {
        "id": "ag-sub", "kind": "antigravity", "tmux_name": "acc-antigravity-sub",
        "project_path": str(tmp_path),
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan), "ACC_FEATURE_KEY": "ag-sub"},
    }
    tracker = {"agents": {"ag-sub": {"kind": "antigravity", "token": "ag-sub", "feature_key": "ag-sub"}}}
    native = MagicMock(return_value={"state": "working"})
    monkeypatch.setattr(publisher, "read_launch_status", native)

    # 2 workflow subagents vs 1 pane subagent -> max(2, 1) == 2.
    entry = build_agent_status_entries(
        tracker, [session], now=now, state_dir=tmp_path, activity_state={},
        capture_pane=lambda _: "? for shortcuts  accept-edits · Gemini 4 Neon · medium · 1 subagent(s)",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {}, rate_limit_status={},
    )[0]
    assert entry.phase == PHASE_RUNNING
    assert entry.active_subagents == 2
    assert entry.as_dict(now=now)["active_subagents"] == 2

    # 2 workflow subagents vs 3 pane subagents -> max(2, 3) == 3.
    entry = build_agent_status_entries(
        tracker, [session], now=now, state_dir=tmp_path, activity_state={},
        capture_pane=lambda _: "? for shortcuts  accept-edits · Gemini 4 Neon · medium · 3 subagent(s)",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {}, rate_limit_status={},
    )[0]
    assert entry.active_subagents == 3

    # Idle session reports 0 and omits active_subagents.
    native.return_value = {"state": "idle"}
    entry = build_agent_status_entries(
        tracker, [session], now=now, state_dir=tmp_path, activity_state={},
        capture_pane=lambda _: "? for shortcuts  accept-edits · Gemini 4 Neon · medium · 3 subagent(s)",
        tmux_has_session=lambda _: True, tmux_session_starts=lambda: {}, rate_limit_status={},
    )[0]
    assert entry.phase != PHASE_RUNNING
    assert entry.active_subagents == 0
    assert "active_subagents" not in entry.as_dict(now=now)
    print(None)
