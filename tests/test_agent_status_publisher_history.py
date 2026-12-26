"""test_agent_status_publisher checks: history scenarios (split from tests/test_agent_status_publisher.py)."""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress
from lifecycle_common import resolve_lifecycle_decision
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


def test_work_history_survives_a_reboot_and_is_published(
    tmp_path: Path, monkeypatch
):
    """Regression: a restored terminal reported the restore, not its last work.

    The first ticks watch a run happen two days ago and end. The last tick is
    the restore after a reboot: the tracker has a brand-new agent record whose
    ``started_at`` is minutes old and no turn history at all, yet the row must
    still publish the two-day-old work instant so the grey label reads
    ``2d ago`` instead of resetting to the restore.
    """
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    worked = _now() - timedelta(days=2, minutes=5)
    registry = [_codex_registry_row()]
    working_state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": True,
                "active_started_at": worked.isoformat(),
                "started_at": worked.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    history = WorkHistory.load(state_dir=tmp_path)
    activity: dict[str, dict[str, object]] = {}
    busy_pane = "\u2022 Working (17s \u2022 esc to interrupt)\n\n\u203a \n"
    idle_pane = "\u203a \n"

    def _tick(state, moment, pane):
        return publish_agent_status_tick(
            state,
            registry,
            now=moment,
            capture_pane=lambda _n: pane,
            tmux_has_session=lambda n: n == "acc-codex-s1",
            state_dir=tmp_path,
            apply_outlines=False,
            activity_state=activity,
            work_history=history,
        )

    _tick(working_state, worked, busy_pane)
    _tick(working_state, worked + timedelta(seconds=30), idle_pane)
    ended_state = json.loads(json.dumps(working_state))
    ended_state["agents"]["tok"]["active_turn"] = False
    ended_state["agents"]["tok"]["active_completed_at"] = (
        worked + timedelta(seconds=45)
    ).isoformat()
    _tick(ended_state, worked + timedelta(seconds=60), idle_pane)

    stored = json.loads((tmp_path / WORK_HISTORY_FILENAME).read_text())
    assert stored["sessions"]["acc-codex-s1"]["working_since"] == ""
    assert stored["sessions"]["acc-codex-s1"]["last_worked_at"]

    restored = _now()
    restored_state = {
        "agents": {
            "tok2": {
                "token": "tok2",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": (restored - timedelta(minutes=5)).isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    snap = _tick(restored_state, restored, idle_pane)

    row = snap["by_note_id"]["n1"]
    assert row["phase"] == PHASE_DONE
    assert row["last_worked_at"][:10] == worked.isoformat()[:10]
    banner = activity_ages_for_entries([row])["n1"]
    assert banner.text(restored.timestamp()) == "2d ago"


def test_an_idle_terminal_never_writes_the_work_history(tmp_path: Path, monkeypatch):
    """A fleet of idle terminals must cost no history writes at all."""
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    history = WorkHistory.load(state_dir=tmp_path)
    now = _now()
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": (now - timedelta(minutes=10)).isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    publish_agent_status_tick(
        state,
        [_codex_registry_row()],
        now=now,
        capture_pane=lambda _n: "\u203a \n",
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
        work_history=history,
    )
    assert not (tmp_path / WORK_HISTORY_FILENAME).exists()


def test_a_restored_window_publishes_its_own_session_start(
    tmp_path: Path, monkeypatch
):
    """Regression: reopened windows read the checkout's overnight file age.

    A window restored after a reboot is idle and has no work record yet, so
    before the session start was published the only instant its row carried was
    the worktree's last file change — hours old on a window opened minutes ago.
    """
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    opened = now - timedelta(minutes=4)
    monkeypatch.setattr(
        publisher,
        "list_acc_tmux_session_starts",
        lambda: {"acc-codex-s1": opened},
    )
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": opened.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }

    snap = publish_agent_status_tick(
        state,
        [_codex_registry_row()],
        now=now,
        capture_pane=lambda _n: "› \n",
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
    )

    row = snap["by_note_id"]["n1"]
    assert row["session_started_at"] == opened.isoformat()
    # The checkout was last written overnight; the window is four minutes old.
    row["last_change_at"] = (now - timedelta(hours=15)).isoformat()
    row["last_worked_at"] = ""
    banner = activity_ages_for_entries([row])["n1"]
    assert banner.text(now.timestamp()) == "4m ago"


def test_the_session_start_probe_runs_once_for_the_whole_fleet(
    tmp_path: Path, monkeypatch
):
    """Efficiency: one tmux call per tick, not one per terminal."""
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    calls: list[int] = []

    def _probe() -> dict:
        calls.append(1)
        return {}

    registry = [
        dict(_codex_registry_row(), id=f"s{i}", tmux_name=f"acc-codex-s{i}")
        for i in range(1, 4)
    ]
    build_agent_status_entries(
        {"agents": {}},
        registry,
        now=now,
        capture_pane=lambda _n: "› \n",
        tmux_has_session=lambda n: n.startswith("acc-codex-s"),
        activity_state={},
        tmux_session_starts=_probe,
    )

    assert calls == [1]


def test_no_live_terminal_asks_tmux_for_nothing(tmp_path: Path, monkeypatch):
    """A fleet with nothing live must not spawn the probe at all."""
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    calls: list[int] = []

    def _probe() -> dict:
        calls.append(1)
        return {}

    build_agent_status_entries(
        {"agents": {}},
        [_codex_registry_row()],
        now=_now(),
        capture_pane=lambda _n: "",
        tmux_has_session=lambda _n: False,
        activity_state={},
        tmux_session_starts=_probe,
    )

    assert calls == []


def test_a_restored_transcript_repaint_is_not_recorded_as_work(
    tmp_path: Path, monkeypatch
):
    """Regression: every restored window claimed it worked at the restore.

    Parameters: tmp_path - isolated test directory; monkeypatch - dependency patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    worked = now - timedelta(hours=6)
    opened = now - timedelta(seconds=20)
    monkeypatch.setattr(
        publisher,
        "list_acc_tmux_session_starts",
        lambda: {"acc-codex-s1": opened},
    )
    history = _restore_history(tmp_path, worked)
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": opened.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    activity: dict[str, dict[str, object]] = {}
    replay = ["  Reading the project instructions and skills first.\n"]

    def _tick(moment):
        # Each tick paints one more line of the resumed transcript.
        """Check the public task clock behavior.

        Parameters: moment - UTC tick time.
        Returns: public status result.
        """
        print(f"moment={moment}")
        replay.append(f"  restored transcript line {len(replay)}\n")
        result = publish_agent_status_tick(
            state,
            [_codex_registry_row()],
            now=moment,
            capture_pane=lambda _n: "".join(replay),
            tmux_has_session=lambda n: n == "acc-codex-s1",
            state_dir=tmp_path,
            apply_outlines=False,
            activity_state=activity,
            work_history=history,
        )
        print(result)
        return result

    _tick(opened + timedelta(seconds=5))
    snap = _tick(now)

    row = snap["by_note_id"]["n1"]
    # The bug's own evidence path: RUNNING inferred purely from the repaint.
    assert row["phase"] == "INIT"
    assert row["phase_reason"] == "awaiting-task-start"
    # ... which must not touch the one fact that outlives the reboot.
    assert row["last_worked_at"][:19] == worked.isoformat()[:19]
    assert row["run_started_at"] == ""
    banner = activity_ages_for_entries([row])["n1"]
    assert banner.text(now.timestamp()) == "6h ago"
    print(None)


def test_a_codex_restore_stays_idle_until_task_start(
    tmp_path: Path, monkeypatch
):
    """A restored spinner stays idle until a native task-start event.

    Parameters: tmp_path - isolated test directory; monkeypatch - dependency patch fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    now = _now()
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    now = _now()
    opened = now - timedelta(seconds=20)
    monkeypatch.setattr(
        publisher,
        "list_acc_tmux_session_starts",
        lambda: {"acc-codex-s1": opened},
    )
    history = _restore_history(tmp_path, now - timedelta(hours=6))
    state = {
        "agents": {
            "tok": {
                "token": "tok",
                "kind": "codex",
                "feature_key": "fk",
                "active_turn": False,
                "started_at": opened.isoformat(),
                "phrase_automation_note_id": "n1",
            }
        }
    }
    busy_pane = "• Working (17s • esc to interrupt)\n\n› \n"
    snap = publish_agent_status_tick(
        state,
        [_codex_registry_row()],
        now=now,
        capture_pane=lambda _n: busy_pane,
        tmux_has_session=lambda n: n == "acc-codex-s1",
        state_dir=tmp_path,
        apply_outlines=False,
        activity_state={},
        work_history=history,
    )

    row = snap["by_note_id"]["n1"]
    assert row["phase"] == "INIT"
    assert row["phase_reason"] == "awaiting-task-start"
    assert row["run_started_at"] == ""
    assert row["last_worked_at"][:19] != now.isoformat()[:19]
    print(None)


@pytest.mark.parametrize("active_turn", [False, True])
def test_first_keystroke_does_not_wait_for_recent_activity_grace(active_turn):
    """Idle typing shows a draft immediately; an active task keeps running."""
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=active_turn, pane_text="› x\n",
        last_activity_at=_now(), pane_write_at=_now(), now=_now(),
    )
    assert (decision.phase, decision.reason) == (
        (PHASE_RUNNING, "active-turn-with-draft") if active_turn
        else (PHASE_DRAFT, "typed-draft")
    )


@pytest.mark.parametrize("date", ["Sep 27 at 10:39 AM", "Yesterday at 10:39 AM", "1:33 AM"])
def test_dated_completion_footer_ends_stale_codex_hook(date):
    """Restored Codex footers include the completion date before its time."""
    pane = f"Worked for 6m 17s · {date}\n› Ask Codex to do anything\n"
    assert pane_turn_completed(pane)
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=True,
        agent={"active_started_at": (_now() - timedelta(minutes=2)).isoformat()},
        pane_text=pane, last_activity_at=_now(), now=_now(),
    )
    assert (decision.phase, decision.reason) == (PHASE_DONE, "completed-footer")


@pytest.mark.parametrize("active_turn", [False, True])
def test_codex_history_browsing_is_not_new_agent_work(active_turn):
    """Changing the historical viewport cannot start an inactive turn."""
    pane = (
        "• Reviewing the benchmark results\n"
        "↓ Back to bottom · esc\n› Ask Codex to do anything\n"
        "GPT-6.1-Sol high · Goal achieved (2h 9m)\n"
        "Earlier messages available. enter/esc latest · ? shortcuts\n"
    )
    decision = resolve_lifecycle_decision(
        alive=True, active_turn=active_turn, pane_text=pane,
        last_activity_at=_now(), pane_write_at=_now(), now=_now(),
    )
    assert decision.phase == (PHASE_RUNNING if active_turn else PHASE_DONE)


def test_completed_footer_freezes_work_history_despite_stale_active_hook(tmp_path):
    now = _now()
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "fk",
        "active_turn": True, "active_started_at": (now - timedelta(minutes=5)).isoformat(),
    }}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-finished",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    history.observe("acc-finished", working=True, now=now - timedelta(seconds=1))
    activity = {}
    stamps = []
    for at in (now, now + timedelta(seconds=1), now + timedelta(seconds=12)):
        entry = build_agent_status_entries(
            state, registry, now=at,
            capture_pane=lambda _: "Worked for 6m 17s · Sep 27 at 10:39 AM\n› Ask Codex to do anything\n",
            tmux_has_session=lambda _: True, work_history=history,
            activity_state=activity, tmux_session_starts=lambda: {},
        )[0]
        assert entry.phase == "DONE"
        assert history.get("acc-finished").working_since is None
        stamps.append(entry.last_worked_at)
    assert stamps == [now, now, now]


def test_ready_glow_ignores_startup_and_quiet_redraw_until_final_footer(tmp_path):
    """Verify lifecycle and completion through the public publisher.

    Parameters: tmp_path - isolated tracker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-glow"}]
    history = WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME)
    state = {"agents": {"run": {"token": "run", "kind": "codex", "feature_key": "clock",
        "active_turn": False, "active_started_at": ""}}}
    registry[0]["launch_env"] = {"ACC_FEATURE_KEY": "clock"}
    activity = {}
    syncer = MagicMock()

    def sample(seconds, pane):
        """Verify lifecycle and completion through the public publisher.

        Parameters: seconds - elapsed fixture seconds; pane - captured terminal output.
        Returns: public status result.
        """
        print(f"seconds={seconds} pane={pane}")
        if seconds in (1, 16):
            state["agents"]["run"]["active_turn"] = True
        if seconds in (14, 20):
            state["agents"]["run"]["active_turn"] = False
        entries = build_agent_status_entries(
            state, registry, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            work_history=history, activity_state=activity, tmux_session_starts=lambda: {},
        )
        apply_outlines_from_entries(entries, outline_sync=syncer)
        output = syncer.sync.call_args.kwargs["completion_ids"]
        print(output)
        return output

    # Restored idle transcript is not a newly finished task.
    assert sample(0, "Worked for 2m · 1:33 AM\n› Ask Codex to do anything\n") == {}
    assert sample(1, "• Working (1s • esc to interrupt)\n› \n") == {}
    assert sample(3, "• Working (3s • esc to interrupt)\n› \n") == {}
    # The start/redraw gap that reproduced the user's false glow.
    assert sample(14, "Worked for 2m · 1:33 AM\n› Ask Codex to do anything\n") == {}
    assert sample(15, "› Ask Codex to do anything\n") == {}
    assert sample(16, "• Working (16s • esc to interrupt)\n› \n") == {}
    assert sample(18, "• Working (18s • esc to interrupt)\n› \n") == {}
    final = "Worked for 18s · 1:34 AM\n› Ask Codex to do anything\n"
    completion = (now + timedelta(seconds=20)).isoformat()
    assert sample(20, final) == {"acc-glow": completion}
    assert sample(24, final) == {"acc-glow": completion}
    assert sample(30, final) == {"acc-glow": completion}
    assert sample(31, final.replace("Ask Codex to do anything", "please run the next task")) == {}
    print(None)


def test_native_completion_hook_triggers_glow_without_a_final_footer(tmp_path):
    now = _now()
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "fk", "active_turn": False,
        "active_started_at": (now - timedelta(seconds=2)).isoformat(),
        "active_completed_at": now.isoformat(),
    }}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-hook",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    entry = build_agent_status_entries(
        state, registry, now=now, capture_pane=lambda _: "› Ask Codex to do anything\n",
        tmux_has_session=lambda _: True, work_history=WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME),
        activity_state={}, tmux_session_starts=lambda: {},
    )[0]
    assert entry.phase == "DONE"
    assert entry.ready_completed_at == now


def test_confirmed_completion_survives_publisher_restart_and_footer_scroll(tmp_path):
    """Verify lifecycle and completion through the public publisher.

    Parameters: tmp_path - isolated tracker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    now = _now()
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-durable"}]
    state = {"agents": {"run": {"token": "run", "kind": "codex", "feature_key": "clock",
        "active_turn": False, "active_started_at": ""}}}
    registry[0]["launch_env"] = {"ACC_FEATURE_KEY": "clock"}
    activity = {}
    syncer = MagicMock()

    def sample(seconds, pane):
        """Verify lifecycle and completion through the public publisher.

        Parameters: seconds - elapsed fixture seconds; pane - captured terminal output.
        Returns: public status result.
        """
        print(f"seconds={seconds} pane={pane}")
        if seconds in (0, 44):
            state["agents"]["run"]["active_turn"] = True
        if seconds == 4:
            state["agents"]["run"]["active_turn"] = False
        result = publisher.publish_agent_status_tick(
            state, registry, now=now + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            state_dir=tmp_path, activity_state=activity, outline_sync=syncer,
            rate_limit_status={},
        )
        output = result["entries"][0]
        print(output)
        return output

    assert sample(0, "• Working (1s • esc to interrupt)\n› \n")["ready_completed_at"] == ""
    sample(2, "• Working (3s • esc to interrupt)\n› \n")
    final = "Worked for 3s · 1:34 AM\n› Ask Codex to do anything\n"
    stamp = sample(4, final)["ready_completed_at"]
    assert stamp == (now + timedelta(seconds=4)).isoformat()
    activity.clear()  # The restarted publisher has no pane cache.
    assert sample(40, final)["ready_completed_at"] == stamp
    # View changes can hide the final marker without starting another turn.
    row = sample(42, "› Ask Codex to do anything\n")
    assert row["phase"] == "DONE"
    assert row["ready_completed_at"] == stamp
    assert syncer.sync.call_args.kwargs["completion_ids"] == {"acc-durable": stamp}
    # A real new run still suppresses the previous completion.
    assert sample(44, "• Working (1s • esc to interrupt)\n› \n")["phase"] == "RUNNING"
    assert sample(45, "› Ask Codex to do anything\n")["ready_completed_at"] == ""
    assert sample(46, "• Working (3s • esc to interrupt)\n› \n")["ready_completed_at"] == ""
    print(None)


def test_confirmed_completion_outlives_stale_active_hook_when_footer_hidden(tmp_path):
    now = _now()
    state = {"agents": {"tok": {
        "token": "tok", "kind": "codex", "feature_key": "fk", "active_turn": True,
        "active_started_at": (now - timedelta(minutes=5)).isoformat(),
    }}}
    registry = [{"id": "session", "kind": "codex", "tmux_name": "acc-ready",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    activity = {"acc-ready": {"ready_completed_at": now.isoformat()}}
    row = build_agent_status_entries(
        state, registry, now=now + timedelta(seconds=40),
        capture_pane=lambda _: "› Ask Codex to do anything\n",
        tmux_has_session=lambda _: True, activity_state=activity,
        work_history=WorkHistory(path=tmp_path / WORK_HISTORY_FILENAME),
        tmux_session_starts=lambda: {},
    )[0]
    assert row.phase == "DONE"
    assert row.ready_completed_at == now


@pytest.mark.parametrize(
    ("label", "pane_at", "active_turn", "expected"),
    [
        ("welcome screen", lambda s: "loading\n" if s < 22 else "Welcome to Mistral Vibe\nEnter continue\n",
         False, {22: "DONE", 60: "DONE", 95: "DONE", 140: "DONE"}),
        ("output after startup", lambda s: "loading\n" if s < 100 else "new output\n",
         False, {22: "DONE", 100: "RUNNING"}),
        ("hooked turn", lambda s: "loading\n" if s < 22 else "resumed work\n",
         True, {22: "RUNNING", 60: "RUNNING"}),
        ("live spinner", lambda s: "loading\n" if s < 22 else "⠸ Generating… (26m39s Esc/Ctrl+C to interrupt)\n",
         False, {22: "RUNNING", 60: "RUNNING"}),
    ],
)
def test_startup_paint_alone_is_not_published_as_running(
    tmp_path: Path, monkeypatch, label, pane_at, active_turn, expected
):
    """Regression: a restored Vibe setup screen was counted as a running agent.

    Parameters: tmp_path - isolated state; monkeypatch - patch fixture; label - case name; pane_at - screen by session age; active_turn - hook state; expected - phase by session age.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch} label={label} pane_at={pane_at} active_turn={active_turn} expected={expected}")
    monkeypatch.setenv("ACC_TRACKER_STATE_DIR", str(tmp_path))
    opened = _now()
    monkeypatch.setattr(
        publisher, "list_acc_tmux_session_starts", lambda: {"acc-vibe-s1": opened}
    )
    agent = {
        "token": "tok", "kind": "vibe", "feature_key": "fk",
        "active_turn": active_turn, "started_at": opened.isoformat(),
        "active_started_at": opened.isoformat() if active_turn else "",
    }
    registry = [{"id": "s1", "kind": "vibe", "tmux_name": "acc-vibe-s1",
                 "launch_env": {"ACC_FEATURE_KEY": "fk"}}]
    activity: dict[str, dict[str, object]] = {}
    history = WorkHistory.load(state_dir=tmp_path)
    for age in sorted({4, 10, *expected}):
        row = publish_agent_status_tick(
            {"agents": {"tok": agent}}, registry,
            now=opened + timedelta(seconds=age),
            capture_pane=lambda _n: pane_at(age),
            tmux_has_session=lambda _n: True,
            state_dir=tmp_path, apply_outlines=False,
            activity_state=activity, work_history=history,
        )["by_tmux"]["acc-vibe-s1"]
        if age in expected:
            assert (row["phase"], row["run_active"]) == (
                expected[age], expected[age] == "RUNNING"
            ), (label, age, row["phase_reason"])
    print(None)
