"""test_agent_tracker_runtime checks: session_watch scenarios (split from tests/test_agent_tracker_runtime.py)."""

from __future__ import annotations
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace
import pytest
from contextlib import redirect_stdout, contextmanager
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tracker_project_context
import tracker_sessions

from test_agent_tracker_runtime_common import (
    ROOT,
    TRACKER_PATH,
    _TtyStdin,
    _capture_agent_tts,
    _patch_qr_direct_launch,
    _silent_args,
    _write_lmstudio_selection,
    load_tracker_module,
)


def test_monitor_runs_inside_independent_status_publisher(monkeypatch):
    """The slow tracker loop must not own the cadence of status publication.

    Parameters: monkeypatch - isolated publisher and loop hooks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    active = []

    @contextmanager
    def background(state_reader, registry_reader, completion_text):
        """Keep the publisher active for the entire tracker loop.

        Parameters: state_reader - tracker state query; registry_reader - session query; completion_text - resolver for pending completion speech.
        Returns: context marking the publisher's lifetime.
        """
        print(f"state_reader={state_reader} registry_reader={registry_reader} completion_text={completion_text}")
        assert state_reader is tracker.load_state
        assert registry_reader is tracker.list_sessions
        assert completion_text is tracker.agent_completion_text
        active.append(True)
        yield
        active.pop()
        print(None)

    @contextmanager
    def activity_background():
        """Keep the isolated activity worker active during the monitor.

        Parameters: none.
        Returns: context marking the activity worker's lifetime.
        """
        print("parameters=none")
        active.append("activity")
        yield
        active.pop()
        print(None)

    def monitor_loop(guard, *, output=None):
        """Assert the publisher is live while the dashboard loop runs.

        Parameters: guard - runtime source guard; output - dashboard console.
        Returns: successful exit status.
        """
        print(f"guard={guard} output={output}")
        assert active == [True, "activity"]
        assert output is not None
        print(0)
        return 0

    monkeypatch.setattr(tracker, "background_status_publisher", background)
    monkeypatch.setattr(tracker, "background_idle_codex_probes", lambda: __import__("contextlib").nullcontext())
    monkeypatch.setattr(tracker, "background_activity_publisher", activity_background)
    monkeypatch.setattr(tracker, "_monitor_loop", monitor_loop)
    assert tracker.cmd_monitor(None) == 0
    assert not active
    print(None)


def test_status_registry_reads_do_not_lock_or_rewrite_saved_sessions(monkeypatch, tmp_path):
    """Fast polling must neither block behind writers nor rewrite the registry."""
    path = tracker_sessions.registry_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"sessions": {
        "old": {"id": "old", "last_opened_at": "2026-01-01"},
        "new": {"id": "new", "last_opened_at": "2026-09-20"},
    }}))
    before = path.stat().st_mtime_ns

    def forbidden_lock(*args):
        raise AssertionError("read-only polling acquired a write lock")

    monkeypatch.setattr(tracker_sessions, "locked_registry", forbidden_lock)
    assert [row["id"] for row in tracker_sessions.list_sessions(tmp_path)] == ["new", "old"]
    assert path.stat().st_mtime_ns == before
    assert tracker_sessions.list_sessions(tmp_path / "missing") == []
    assert not (tmp_path / "missing").exists()


def test_session_roots_include_registered_codex_accounts(monkeypatch, tmp_path):
    """Account-two turns must reach the same watcher as default-account turns."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(tracker, "list_instances", lambda: [
        {"home": str(tmp_path / ".codex")},
        {"home": str(tmp_path / ".codex-account-2")},
    ])
    roots = tracker.session_roots()
    assert tmp_path / ".codex-account-2/sessions" in roots
    assert len(roots) == len(set(roots))


@pytest.mark.parametrize("finished", [False, True])
@pytest.mark.parametrize("old_binding", [False, True])
def test_watch_recovers_exact_account_turn_without_replaying_history(monkeypatch, tmp_path, finished, old_binding):
    """Restart recovery binds by conversation, preserving its native start."""
    tracker = load_tracker_module()
    home = tmp_path / ".codex-account-2"
    path = home / "sessions/rollout-thread-a.jsonl"
    path.parent.mkdir(parents=True)
    records = [
        {"type": "session_meta", "payload": {"id": "thread-a", "cwd": "/repo"}},
        {"timestamp": "2026-09-30T12:00:00Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn-a"}},
        {"type": "turn_context", "payload": {"turn_id": "turn-a", "cwd": "/repo"}},
        {"type": "event_msg", "payload": {"type": "user_message", "message": "historical prompt"}},
    ]
    if finished:
        records.append({"timestamp": "2026-09-30T12:10:00Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn-a"}})
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    agents = {
        "a": {"token": "a", "kind": "codex", "feature_key": "feature-a", "codex_home": str(home), "cwd": "/repo", "active_turn": False},
        "b": {"token": "b", "kind": "codex", "feature_key": "feature-b", "codex_home": str(home), "cwd": "/repo", "active_turn": True, "active_turn_id": "turn-b", "active_started_at": "keep"},
    }
    state = {"agents": agents, "session_watch_initialized": True, "session_offsets": {str(path): path.stat().st_size}}
    if old_binding:
        state["session_context"] = {str(path): {"lifecycle_agent_token": "a"}}
    monkeypatch.setattr(tracker, "list_session_files", lambda: [path])
    monkeypatch.setattr(tracker, "list_sessions", lambda: [{
        "kind": "codex", "runtime_session_id": "thread-a",
        "launch_env": {"CODEX_HOME": str(home), "ACC_FEATURE_KEY": "feature-a"},
    }])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    monkeypatch.setattr(tracker, "refresh_agent_window_title", lambda *_: pytest.fail("history title replay"))
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *_: pytest.fail("history speech replay"))
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda *_: None)
    tracker.watch_session_logs_once(state)
    assert agents["a"]["active_turn"] is not finished
    assert agents["a"]["active_turn_id"] == ("" if finished else "turn-a")
    if finished:
        assert tracker.parse_time(agents["a"]["active_completed_at"]) == tracker.parse_time("2026-09-30T12:10:00Z")
    assert tracker.parse_time(agents["a"]["active_started_at"]) == tracker.parse_time("2026-09-30T12:00:00Z")
    assert agents["b"]["active_started_at"] == "keep"
    tracker.watch_session_logs_once(state)
    assert agents["a"]["active_started_at"].startswith("2026-09-30T12:00:00")
    with path.open("a") as stream:
        stream.write(json.dumps({"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn-a"}}) + "\n")
    tracker.watch_session_logs_once(state)
    assert agents["a"]["active_turn"] is False
    assert agents["b"]["active_turn"] is True


@pytest.mark.parametrize("end_type", ["task_complete", "turn_aborted"])
def test_stale_session_end_cannot_complete_a_newer_turn(monkeypatch, tmp_path, end_type):
    """Delayed end records are scoped to their turn; aborts end only that turn."""
    tracker = load_tracker_module()
    path = tmp_path / "rollout.jsonl"
    agent = {"token": "a", "kind": "codex", "active_turn": True,
             "active_turn_id": "new", "active_started_at": "keep"}
    state = {"agents": {"a": agent}, "session_agent_tokens": {str(path): "a"},
             "session_context": {str(path): {"turn_id": "new"}}}
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda *_: None)
    for turn in ("old", "new"):
        tracker.process_session_line(state, path, json.dumps({
            "type": "event_msg", "payload": {"type": end_type, "turn_id": turn},
        }))
        assert agent["active_turn"] is (turn == "old")
    assert agent["active_started_at"] == "keep"


def test_reopened_historical_unfinished_turn_does_not_restart_timer(monkeypatch, tmp_path):
    """A pre-restore task start alone cannot prove current work."""
    tracker = load_tracker_module()
    path = tmp_path / "sessions/rollout-thread-old.jsonl"
    path.parent.mkdir()
    path.write_text(json.dumps({"timestamp": "2026-09-29T12:00:00Z", "type": "event_msg",
                               "payload": {"type": "task_started", "turn_id": "old"}}) + "\n")
    agent = {"token": "restored", "kind": "codex", "feature_key": "fk",
             "started_at": "2026-09-30T12:00:00Z", "active_turn": False}
    state = {"agents": {"restored": agent}}
    monkeypatch.setattr(tracker, "list_sessions", lambda: [{
        "kind": "codex", "runtime_session_id": "thread-old",
        "launch_env": {"CODEX_HOME": str(tmp_path), "ACC_FEATURE_KEY": "fk"},
    }])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    tracker.recover_registered_session_turns(state, [path])
    assert agent["active_turn"] is False
    assert not agent.get("active_started_at")


@pytest.mark.parametrize("stale_binding", [False, True])
def test_foreign_account_rollout_cannot_end_another_project_turn(monkeypatch, tmp_path, stale_binding):
    """A linked old-account copy never owns the current account's events."""
    tracker = load_tracker_module()
    thread = "01a0e294-78d4-7883-9de4-907c965cb673"
    path = tmp_path / ".codex/sessions" / f"rollout-2026-10-01T12-00-00-{thread}.jsonl"
    agent = {"token": "shortcut", "kind": "codex", "cwd": "/repo",
             "feature_key": "shortcut-key", "active_turn": True,
             "active_turn_id": "shortcut-turn", "active_started_at": "keep"}
    state = {"agents": {"shortcut": agent}, "session_context": {str(path): {
        "cwd": "/repo", "turn_id": "foreign-turn",
    }}}
    if stale_binding:
        state["session_agent_tokens"] = {str(path): "shortcut"}
    monkeypatch.setattr(tracker, "list_sessions", lambda: [{
        "kind": "codex", "runtime_session_id": thread,
        "launch_env": {"CODEX_HOME": str(tmp_path / ".codex-account-2"),
                       "ACC_FEATURE_KEY": "shortcut-key"},
    }])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda *_: None)
    tracker.process_session_line(state, path, json.dumps({
        "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "foreign-turn"},
    }))
    assert agent["active_turn"] is True
    assert agent["active_turn_id"] == "shortcut-turn"
    assert agent["active_started_at"] == "keep"


@pytest.mark.parametrize("previous_context", [False, True])
@pytest.mark.parametrize("end_type", ["task_complete", "turn_aborted"])
def test_registered_task_starts_before_delayed_turn_context(monkeypatch, tmp_path, previous_context, end_type):
    """Preserve native start time and speech while a previous footer remains.

    Parameters: monkeypatch - side effect fixture; tmp_path - isolated account home;
        previous_context - whether an old turn was recorded; end_type - native stop or completion event.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} previous_context={previous_context} end_type={end_type}")
    import agent_status_publisher as publisher
    from datetime import timedelta
    from agent_work_history import WorkHistory

    tracker = load_tracker_module()
    thread = "01a0f6cc-3331-7161-a961-d8023e2100d8"
    home = tmp_path / ".codex-account-2"
    path = home / "sessions" / f"rollout-{thread}.jsonl"
    old_start = "2026-10-01T13:49:14.119+00:00"
    started = "2026-10-01T13:49:36.029+00:00"
    agent = {"token": "navigation", "kind": "codex", "feature_key": "fk",
             "active_turn": False, "active_started_at": old_start,
             "active_completed_at": "2026-10-01T13:49:33.531+00:00"}
    sibling = {"token": "sibling", "kind": "codex", "feature_key": "other",
               "cwd": "/repo", "active_turn": False}
    state = {"agents": {"navigation": agent, "sibling": sibling}}
    if previous_context:
        state["session_context"] = {str(path): {"session_id": thread, "cwd": "/repo",
            "turn_id": "previous", "turn_context_turn_id": "previous",
            "last_completed_turn_id": "previous"}}
    registry = {"id": "navigation", "kind": "codex", "tmux_name": "acc-navigation",
                "runtime_session_id": thread,
                "launch_env": {"CODEX_HOME": str(home), "ACC_FEATURE_KEY": "fk"}}
    monkeypatch.setattr(tracker, "list_sessions", lambda: [registry])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    monkeypatch.setattr(tracker, "refresh_agent_window_title", lambda *_: None)
    monkeypatch.setattr(tracker, "update_all_finished_announcement", lambda *_: None)
    starts = []
    monkeypatch.setattr(tracker, "announce_prompt_start_async", starts.append)
    tracker.process_session_line(state, path, json.dumps({"timestamp": started,
        "type": "event_msg", "payload": {"type": "task_started", "turn_id": "new"}}))
    assert agent["active_turn"] is True
    assert tracker.parse_time(agent["active_started_at"]) == tracker.parse_time(started)
    assert agent["active_turn_id"] == "new"
    assert sibling["active_turn"] is False

    history = {}
    work_history = WorkHistory(path=tmp_path / "work-history.json")
    pane = "Worked for 19s\n› Ask Codex to do anything\n"
    reference = tracker.parse_time(started)
    for seconds in (0, 3, 15, 155):
        entry = publisher.build_agent_status_entries(
            state, [registry], now=reference + timedelta(seconds=seconds),
            capture_pane=lambda _: pane, tmux_has_session=lambda _: True,
            tmux_session_starts=lambda: {}, activity_state=history,
            work_history=work_history,
        )[0]
        assert entry.phase == "RUNNING"
        assert entry.run_started_at == reference
        assert entry.as_dict(now=reference + timedelta(seconds=seconds))["run_active"] is True
    tracker.process_session_line(state, path, json.dumps({"type": "turn_context",
        "payload": {"cwd": "/repo", "turn_id": "new"}}))
    assert tracker.parse_time(agent["active_started_at"]) == tracker.parse_time(started)
    tracker.process_session_line(state, path, json.dumps({"type": "event_msg",
        "payload": {"type": end_type, "turn_id": "new"}}))
    assert agent["active_turn"] is False
    assert tracker.parse_time(agent["active_started_at"]) == tracker.parse_time(started)
    assert starts == [agent]
    print(None)


def test_startup_waits_for_exact_registry_identity_then_recovers(monkeypatch, tmp_path):
    """Late runtime-id capture recovers the original start without cwd guessing."""
    tracker = load_tracker_module()
    thread = "01a0f6cc-3331-7161-a961-d8023e2100d8"
    home = tmp_path / ".codex-account-2"
    path = home / "sessions" / f"rollout-{thread}.jsonl"
    path.parent.mkdir(parents=True)
    started = "2026-10-01T13:49:36.029Z"
    record = {"timestamp": started, "type": "event_msg",
              "payload": {"type": "task_started", "turn_id": "new"}}
    path.write_text(json.dumps(record) + "\n")
    agent = {"token": "navigation", "kind": "codex", "cwd": "/repo",
             "feature_key": "fk", "active_turn": False}
    sibling = {"token": "sibling", "kind": "codex", "cwd": "/repo",
               "feature_key": "other", "active_turn": True,
               "active_turn_id": "sibling-turn", "active_started_at": "keep"}
    state = {"agents": {"navigation": agent, "sibling": sibling},
             "session_context": {str(path): {"cwd": "/repo"}}}
    rows = []
    monkeypatch.setattr(tracker, "list_sessions", lambda: rows)
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    tracker.process_session_line(state, path, json.dumps(record))
    assert agent["active_turn"] is False
    assert sibling["active_turn_id"] == "sibling-turn"
    assert sibling["active_started_at"] == "keep"
    rows.append({"kind": "codex", "runtime_session_id": thread,
                 "launch_env": {"CODEX_HOME": str(home), "ACC_FEATURE_KEY": "fk"}})
    tracker.recover_registered_session_turns(state, [path])
    assert agent["active_turn"] is True
    assert agent["active_turn_id"] == "new"
    assert tracker.parse_time(agent["active_started_at"]) == tracker.parse_time(started)
    assert sibling["active_turn_id"] == "sibling-turn"
    assert sibling["active_started_at"] == "keep"


def test_turn_recovery_checks_paths_only_for_matching_names(monkeypatch, tmp_path):
    """Unrelated rollouts must not cost a path comparison while the state lock is held.

    Parameters: monkeypatch - replaces tracker readers; tmp_path - isolated rollout home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    thread = "01a0f6cc-3331-7161-a961-d8023e2100d8"
    home = tmp_path / ".codex"
    sessions = home / "sessions"
    sessions.mkdir(parents=True)
    path = sessions / f"rollout-{thread}.jsonl"
    path.write_text(json.dumps({"timestamp": "2026-10-01T13:49:36.029Z", "type": "event_msg",
                                "payload": {"type": "task_started", "turn_id": "new"}}) + "\n")
    foreign = tmp_path / "elsewhere" / path.name
    unrelated = [sessions / f"rollout-{index}.jsonl" for index in range(50)]
    agent = {"token": "one", "kind": "codex", "cwd": "/repo", "feature_key": "fk", "active_turn": False}
    state = {"agents": {"one": agent}, "session_context": {str(path): {"cwd": "/repo"}}}
    monkeypatch.setattr(tracker, "list_sessions", lambda: [
        {"kind": "codex", "runtime_session_id": thread,
         "launch_env": {"CODEX_HOME": str(home), "ACC_FEATURE_KEY": "fk"}}])
    monkeypatch.setattr(tracker, "append_log", lambda _: None)
    compared = []
    original = Path.is_relative_to

    def counted(self, *other):
        """Record each compared path.

        Parameters: self - candidate path; other - comparison roots.
        Returns: the original comparison result.
        """
        print(f"self={self} other={other}")
        compared.append(self)
        result = original(self, *other)
        print(result)
        return result

    monkeypatch.setattr(Path, "is_relative_to", counted)
    tracker.recover_registered_session_turns(state, [*unrelated, foreign, path])
    assert agent["active_turn_id"] == "new"
    assert str(foreign) not in state["session_context"]
    assert not set(unrelated) & set(compared)
    print(None)
