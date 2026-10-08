"""Public snapshot regressions for Grok's native goal elapsed clock."""

import json
from datetime import datetime, timedelta, timezone

import pytest

import agent_status_publisher
from acc_model_status_bar import format_agent_phase_label
from agent_status_publisher import publish_agent_status_tick
from agent_work_history import WorkHistory

NOW = datetime(2026, 10, 8, 8, 56, 40, tzinfo=timezone.utc)
GOAL_START = NOW - timedelta(minutes=28)


@pytest.mark.parametrize("home_source", ["GROK_HOME", "CODEX_HOME", "default"])
def test_grok_native_goal_clock_repairs_late_observation(home_source, tmp_path, monkeypatch):
    """Publish the exact goal start across subagent stages and tracker reloads.

    Parameters: home_source - native home selection; tmp_path - isolated homes
        and tracker state; monkeypatch - dependency and environment fixture.
    Returns: None.
    """
    print(f"home_source={home_source} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setattr(agent_status_publisher, "list_acc_tmux_session_starts", lambda: {})
    home = tmp_path / "native"
    monkeypatch.setenv("GROK_HOME", str(home))
    env = {} if home_source == "default" else {home_source: str(home)}
    # A different selected account and a sibling session must never win.
    other = tmp_path / "other" / "sessions" / "project" / "thread" / "goal"
    other.mkdir(parents=True)
    (other / "state.json").write_text(json.dumps({"status": "active", "created_at": (NOW - timedelta(days=2)).isoformat()}))
    if home_source == "GROK_HOME":
        env["CODEX_HOME"] = str(tmp_path / "other")
    goal_dir = home / "sessions" / "%2Flaunch%2Fproject" / "thread" / "goal"
    goal_dir.mkdir(parents=True)
    goal_file = goal_dir / "state.json"
    goal_file.write_text(json.dumps({"status": "active", "created_at": GOAL_START.isoformat(), "elapsed_ms": 1}))
    sibling = goal_dir.parent.parent / "foreign" / "goal"
    sibling.mkdir(parents=True)
    (sibling / "state.json").write_text(json.dumps({"status": "active", "created_at": (NOW - timedelta(days=1)).isoformat()}))
    registry = [{"id": "grok", "kind": "grok", "tmux_name": "acc-grok-test",
                 "runtime_session_id": "thread", "launch_env": env}]
    pane = "⠴ Verifying… 3m42s                        28m0s ⇣196k\n❯\nGrok 4.7 (medium) · always-approve · 196K / 256K (77%) · ctrl+o transcript\n"
    history = WorkHistory.load(state_dir=tmp_path / "tracker")
    task_start = NOW - timedelta(minutes=6)
    history.observe("acc-grok-test", working=True, turn_started_at=task_start, now=task_start)
    history.flush(now=task_start, force=True)
    activity = {"acc-grok-test": {"display_run_started_at": (NOW - timedelta(minutes=6)).isoformat()}}
    kwargs = dict(capture_pane=lambda name: pane, tmux_has_session=lambda name: True,
                  state_dir=tmp_path / "tracker",
                  apply_outlines=False, rate_limit_status={})
    for seconds in (0, 10):
        current = NOW + timedelta(seconds=seconds)
        snapshot = publish_agent_status_tick({"agents": {}}, registry,
            now=current, activity_state=activity if seconds == 0 else {}, **kwargs)
        row = snapshot["by_tmux"]["acc-grok-test"]
        assert row["phase"] == "RUNNING"
        assert row["goal_active"] is True
        assert row["run_started_at"] == GOAL_START.isoformat()
        assert row["task_started_at"] == task_start.isoformat()
        assert format_agent_phase_label(row, now=current) == ("28:00" if seconds == 0 else "28:10")
    # A replacement goal owns a new clock; the saved native state is read anew.
    goal_file.write_text(json.dumps({"status": "active", "created_at": NOW.isoformat()}))
    snapshot = publish_agent_status_tick({"agents": {}}, registry, now=NOW + timedelta(seconds=20), activity_state={}, **kwargs)
    row = snapshot["by_tmux"]["acc-grok-test"]
    assert format_agent_phase_label(row, now=NOW + timedelta(seconds=20)) == "0:20"
    # An active goal must not turn an idle terminal back into a working one.
    pane = "◆ Done in 28m20s\n❯\nGrok 4.7 (medium) · always-approve · 196K / 256K (77%) · ctrl+o transcript\n"
    snapshot = publish_agent_status_tick({"agents": {}}, registry, now=NOW + timedelta(seconds=60), activity_state={}, **kwargs)
    row = snapshot["by_tmux"]["acc-grok-test"]
    assert row["phase"] == "DONE"
    assert row["run_active"] is False
    assert row["run_started_at"] == ""
    print(None)


@pytest.mark.parametrize("goal_state", [None, "broken", "[]", '{"status":"paused"}',
    '{"status":"complete"}', '{"status":"active","created_at":"bad"}'])
def test_grok_unavailable_goal_keeps_task_fallback(goal_state, tmp_path, monkeypatch):
    """Keep the current task clock when native goal timing is unavailable.

    Parameters: goal_state - absent, malformed or inactive native goal JSON;
        tmp_path - isolated account and tracker state; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"goal_state={goal_state} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    monkeypatch.setattr(agent_status_publisher, "list_acc_tmux_session_starts", lambda: {})
    home = tmp_path / "native"
    monkeypatch.setenv("GROK_HOME", str(home))
    goal_dir = home / "sessions" / "project" / "thread" / "goal"
    goal_dir.mkdir(parents=True)
    if goal_state is not None:
        (goal_dir / "state.json").write_text(goal_state)
    registry = [{"id": "grok", "kind": "grok", "tmux_name": "acc-grok-test",
                 "runtime_session_id": "thread", "launch_env": {"GROK_HOME": str(home)}}]
    snapshot = publish_agent_status_tick({"agents": {}}, registry, now=NOW,
        capture_pane=lambda name: "⠸ Thinking… 15s       28m0s ⇣196k\n❯\n",
        tmux_has_session=lambda name: True,
        activity_state={}, state_dir=tmp_path / "tracker", apply_outlines=False,
        rate_limit_status={})
    row = snapshot["by_tmux"]["acc-grok-test"]
    assert row["phase"] == "RUNNING"
    assert row["run_started_at"] == NOW.isoformat()
    assert row["task_started_at"] == NOW.isoformat()
    print(None)
