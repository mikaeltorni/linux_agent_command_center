"""Public checks for active clocks when lifecycle hooks miss the run start."""

from datetime import datetime, timedelta, timezone

import pytest

from acc_model_status_bar import format_agent_phase_label
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_status_publisher import build_agent_status_entries, build_status_snapshot, publish_agent_status_tick
from kitty_outline import AGENT_PHASE_BADGE_COLORS


@pytest.mark.parametrize("footer", [False, True])
def test_codex_project_stays_idle_without_task_start(footer, tmp_path, monkeypatch):
    """Reject pane repaint and advancing Working counters as task activation.

    Parameters: footer - use a Working spinner instead of portfolio output;
        tmp_path - isolated tracker directory; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"footer={footer} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "feature_key": "clock",
        "active_turn": False, "active_started_at": (now - timedelta(days=1)).isoformat()}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "clock"}}]
    activity = {}
    for seconds in (17, 23):
        pane = (f"• Working ({seconds}s • esc to interrupt)\n› " if footer
                else f"Portfolio scan restored output {seconds}\n")
        snapshot = publish_agent_status_tick(state, registry,
            now=now + timedelta(seconds=seconds - 17),
            capture_pane=lambda name: pane, tmux_has_session=lambda name: True,
            activity_state=activity, state_dir=tmp_path, apply_outlines=False,
            rate_limit_status={})
        row = snapshot["by_tmux"]["acc-clock"]
        assert row["phase"] == "DONE"
        assert row["run_active"] is False
        assert row["run_started_at"] == ""
        assert row["last_worked_at"] == ""
        assert row["ready_completed_at"] == ""
    print(None)


@pytest.mark.parametrize("goal", [False, True])
def test_missing_timestamp_starts_a_stable_task_clock(goal, tmp_path, monkeypatch):
    """Time the first active observation without timing the terminal's age.

    Parameters: goal - whether the pane contains an active goal marker;
        tmp_path - isolated state directory; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"goal={goal} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "active_turn": True,
        "feature_key": "clock", "active_started_at": ""}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "clock"}}]
    activity = {}
    pane = "• Working (17s • esc to interrupt)\n› "
    if goal:
        pane += "\nGoal: active"
    kwargs = dict(capture_pane=lambda name: pane, tmux_has_session=lambda name: True,
                  tmux_session_starts=lambda: {}, activity_state=activity)
    first = build_agent_status_entries(state, registry, now=now, **kwargs)[0]
    assert first.phase == "RUNNING"
    assert first.run_started_at == now
    second = build_agent_status_entries(state, registry, now=now + timedelta(seconds=7), **kwargs)[0]
    assert second.run_started_at == now
    # Goal styling is independent of the internal lifecycle and border color.
    from dataclasses import replace
    second = replace(second, goal_active=goal)
    row = build_status_snapshot([second], now=now + timedelta(seconds=7))["entries"][0]
    assert row["run_active"] is True
    banner = activity_ages_for_entries([row])["acc-clock"]
    assert banner.text(now.timestamp() + 7) == "0:07"
    assert banner.rgb == (GOAL_TIMER_RGB if goal else RUN_TIMER_RGB)
    assert AGENT_PHASE_BADGE_COLORS["RUNNING"] == "e6c200"
    pane = "› \n"
    state["agents"]["clock"]["active_turn"] = False
    idle = build_agent_status_entries(state, registry, now=now + timedelta(seconds=40), **kwargs)[0]
    assert idle.phase == "DONE"
    assert idle.run_started_at is None
    pane = "• Working (1s • esc to interrupt)\n› "
    state["agents"]["clock"]["active_turn"] = True
    fresh = build_agent_status_entries(state, registry, now=now + timedelta(seconds=50), **kwargs)[0]
    assert fresh.run_started_at == now + timedelta(seconds=50)
    print(None)


def test_task_clock_survives_publisher_restart(tmp_path, monkeypatch):
    """Restore the first observation clock without restoring work proof.

    Parameters: tmp_path - isolated tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path))
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "active_turn": True,
        "feature_key": "clock", "active_started_at": ""}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "launch_env": {"CODEX_AGENT_FEATURE_KEY": "clock"}}]
    kwargs = dict(capture_pane=lambda name: "• Working (17s • esc to interrupt)\n› ",
        tmux_has_session=lambda name: True, state_dir=tmp_path,
        apply_outlines=False, rate_limit_status={})
    first = publish_agent_status_tick(state, registry, now=now, activity_state={}, **kwargs)
    second = publish_agent_status_tick(state, registry,
        now=now + timedelta(seconds=7), activity_state={}, **kwargs)
    assert first["by_tmux"]["acc-clock"]["run_started_at"] == now.isoformat()
    assert second["by_tmux"]["acc-clock"]["run_started_at"] == now.isoformat()
    assert second["by_tmux"]["acc-clock"]["last_worked_at"] == ""
    assert second["by_tmux"]["acc-clock"]["ready_completed_at"] == ""
    print(None)


def test_active_label_never_falls_back_to_running():
    """Keep active labels clock-shaped even when older payloads lack metadata.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    row = {"phase": "RUNNING", "run_active": False, "run_started_at": (now - timedelta(seconds=17)).isoformat()}
    assert format_agent_phase_label(row, now=now) == "0:17"
    for started in (None, "", "broken"):
        row["run_started_at"] = started
        assert format_agent_phase_label(row, now=now) == "--:--"
    assert format_agent_phase_label({"phase": "DONE"}, now=now) == "DONE"
    assert format_agent_phase_label({"phase": "ATTN"}, now=now) == "ATTN"
    print(None)
