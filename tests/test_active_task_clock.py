"""Public checks for active clocks when lifecycle hooks miss the run start."""

from datetime import datetime, timedelta, timezone

import pytest

from acc_model_status_bar import format_agent_phase_label
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_phase_resolve import run_phase_is_active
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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "feature_key": "clock",
        "active_turn": False, "active_started_at": (now - timedelta(days=1)).isoformat()}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "launch_env": {"ACC_FEATURE_KEY": "clock"}}]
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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "active_turn": True,
        "feature_key": "clock", "active_started_at": ""}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "launch_env": {"ACC_FEATURE_KEY": "clock"}}]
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
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "active_turn": True,
        "feature_key": "clock", "active_started_at": ""}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "launch_env": {"ACC_FEATURE_KEY": "clock"}}]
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


@pytest.mark.parametrize("goal_status", ["active", "paused", "complete"])
def test_goal_clock_survives_working_turn_resets(goal_status, tmp_path, monkeypatch):
    """Use the exact pursued goal clock across starts, completion and replacement.

    Parameters: goal_status - native goal lifecycle; tmp_path - isolated account
        and tracker storage; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"goal_status={goal_status} tmp_path={tmp_path} monkeypatch={monkeypatch}")
    import sqlite3
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path / "tracker"))
    home = tmp_path / "account"
    home.mkdir()
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    goal_start = now - timedelta(minutes=20)
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, created_at_ms INTEGER, updated_at_ms INTEGER, time_used_seconds INTEGER)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?, ?, ?)",
                   ("thread", goal_status, int(goal_start.timestamp() * 1000), int(now.timestamp() * 1000), 1200))
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?, ?, ?)",
                   ("foreign", "active", int((now - timedelta(days=2)).timestamp() * 1000), int(now.timestamp() * 1000), 42))
    agent = {"token": "clock", "kind": "codex", "feature_key": "clock", "active_turn": True}
    state = {"agents": {"clock": agent}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock",
        "runtime_session_id": "thread", "launch_env": {"ACC_FEATURE_KEY": "clock", "CODEX_HOME": str(home)}}]
    activity = {}
    for turn in (now, now + timedelta(seconds=60)):
        with sqlite3.connect(home / "goals_1.sqlite") as db:
            db.execute("UPDATE thread_goals SET time_used_seconds = ?, updated_at_ms = ? WHERE thread_id = 'thread'", (1200 + int((turn - now).total_seconds()), int(turn.timestamp() * 1000)))
        agent["active_started_at"] = turn.isoformat()
        rows = build_agent_status_entries(state, registry, now=turn + timedelta(seconds=5),
            capture_pane=lambda name: "• Working (5s • esc to interrupt)\n› ",
            tmux_has_session=lambda name: True, activity_state=activity)
        row = build_status_snapshot(rows, now=turn + timedelta(seconds=5))["entries"][0]
        expected = goal_start if goal_status == "active" else turn
        assert row["run_started_at"] == expected.isoformat()
        assert row["task_started_at"] == turn.isoformat()
        assert row["goal_active"] is (goal_status == "active")
        expected_label = ("20:05" if turn == now else "21:05") if goal_status == "active" else "0:05"
        assert format_agent_phase_label(row, now=turn + timedelta(seconds=5)) == expected_label
    # An active goal never bypasses the start-event gate for a dormant project.
    agent["active_turn"] = False
    idle = build_agent_status_entries(state, registry, now=now + timedelta(seconds=90),
        capture_pane=lambda name: "• Working (1s • esc to interrupt)\n› ",
        tmux_has_session=lambda name: True, activity_state=activity)[0]
    assert idle.phase == "DONE"
    assert idle.run_started_at is None
    # A newly created goal intentionally starts a new clock.
    with sqlite3.connect(home / "goals_1.sqlite") as db:
        db.execute("UPDATE thread_goals SET status = 'active', created_at_ms = ?, updated_at_ms = ?, time_used_seconds = 1 WHERE thread_id = 'thread'",
                   (int((now + timedelta(seconds=100)).timestamp() * 1000), int((now + timedelta(seconds=101)).timestamp() * 1000)))
    agent["active_turn"] = True
    agent["active_started_at"] = (now + timedelta(seconds=101)).isoformat()
    replaced = build_agent_status_entries(state, registry, now=now + timedelta(seconds=105),
        capture_pane=lambda name: "• Working (4s • esc to interrupt)\n› ",
        tmux_has_session=lambda name: True, activity_state=activity)[0]
    assert replaced.run_started_at == now + timedelta(seconds=100)
    print(None)


def test_workflow_estimate_uses_task_clock_under_goal_clock(tmp_path, monkeypatch):
    """Keep workflow measurements on the current task when display times a goal.

    Parameters: tmp_path - isolated tracker directory; monkeypatch - dependency fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    from unittest.mock import MagicMock
    import agent_task_estimation as estimates
    from agent_workflow_status import WorkflowProgress, WorkflowMicrostep
    now = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
    task_start = now - timedelta(seconds=5)
    goal_start = now - timedelta(minutes=20)
    progress = WorkflowProgress((("Write code", "in_progress"),),
        (WorkflowMicrostep(1, "Write code", "repair", "in_progress", ""),))
    history = MagicMock()
    history.estimate_all.return_value = [{"status": "learning"}]
    monkeypatch.setattr(estimates, "TaskTimeHistory", lambda directory: history)
    monkeypatch.setattr(estimates, "workflow_source", lambda row: tmp_path / "clock.md")
    monkeypatch.setattr(estimates, "read_workflow_progress", lambda source: progress)
    snapshot = {"entries": [{"tmux_name": "acc-clock", "run_active": True,
        "run_started_at": goal_start.isoformat(), "task_started_at": task_start.isoformat()}]}
    estimates.attach_task_estimates(snapshot, [{"tmux_name": "acc-clock", "kind": "codex"}],
        state_dir=tmp_path, now=now)
    assert history.task.call_args.kwargs["run_started_at"] == task_start
    assert snapshot["entries"][0]["task_time_estimate"] == {"status": "learning"}
    print(None)


def test_goal_runtime_excludes_shutdown_gap(tmp_path):
    """Publish accumulated goal work plus the current live interval.

    Parameters: tmp_path - isolated native goal store.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    import sqlite3
    now = datetime(2026, 10, 7, 17, 0, tzinfo=timezone.utc)
    with sqlite3.connect(tmp_path / "goals_1.sqlite") as db:
        db.execute("CREATE TABLE thread_goals (thread_id TEXT, status TEXT, created_at_ms INTEGER, updated_at_ms INTEGER, time_used_seconds INTEGER)")
        db.execute("INSERT INTO thread_goals VALUES (?, ?, ?, ?, ?)", ("thread", "active", int((now - timedelta(hours=5)).timestamp() * 1000), int((now - timedelta(hours=4)).timestamp() * 1000), 3600))
    state = {"agents": {"clock": {"token": "clock", "kind": "codex", "feature_key": "clock", "active_turn": True, "active_started_at": (now - timedelta(seconds=30)).isoformat()}}}
    registry = [{"id": "clock", "kind": "codex", "tmux_name": "acc-clock", "runtime_session_id": "thread", "launch_env": {"ACC_FEATURE_KEY": "clock", "CODEX_HOME": str(tmp_path)}}]
    row = build_agent_status_entries(state, registry, now=now, capture_pane=lambda name: "• Working (30s • esc to interrupt)\n› ", tmux_has_session=lambda name: True, activity_state={})[0]
    assert row.run_started_at == now - timedelta(seconds=3630)
    state["agents"]["clock"]["active_started_at"] = (now - timedelta(hours=5)).isoformat()
    row = build_agent_status_entries(state, registry, now=now, capture_pane=lambda name: "• Working (30s • esc to interrupt)\n› ", tmux_has_session=lambda name: True, tmux_session_starts=lambda: {"acc-clock": now - timedelta(seconds=30)}, activity_state={})[0]
    assert row.run_started_at == now - timedelta(seconds=3630)
    print(None)


@pytest.mark.parametrize("phase", ["ATTN", "DRAFT", "DONE", "STOPPED", "INTERRUPTED", "RATE", "", None])
def test_only_running_keeps_the_run_clock_moving(phase):
    """Waiting and finished phases accrue no run time.

    Parameters: phase - published phase that is not RUNNING.
    Returns: None.
    """
    print(f"phase={phase}")
    assert run_phase_is_active("RUNNING") is True
    assert run_phase_is_active(phase) is False
    print(None)
