"""test_agent_tracker_runtime checks: hooks_events scenarios (split from tests/test_agent_tracker_runtime.py)."""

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
from contextlib import redirect_stdout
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
from tracker_test_support import locked_state_stub


def test_codex_session_complete_waits_for_end_hook(monkeypatch, tmp_path):
    """The watcher ends timer state, then only Stop speaks the stored task."""
    tracker = load_tracker_module()
    path = tmp_path / "rollout.jsonl"
    state = {
        "agents": {
            "codex-run": {
                "token": "codex-run",
                "kind": "codex",
                "label": "Codex Agent",
                "agent_display": "Codex Agent",
                "cwd": "/home/mk/projects/agent_command_center",
                "project_path": "/home/mk/projects/agent_command_center",
                "project_name": "Agent Command Center",
                "task_description": "",
                "active_turn": False,
                "voice": "af_test",
                "codex_home": str(Path.home() / ".codex"),
            }
        },
        "session_context": {str(path): {"cwd": "/home/mk/projects/agent_command_center"}},
        "qwen_queue": [],
        "settings": {},
    }
    captured = {}
    announcements = []

    def fake_announce_finish_once(*args, **kwargs):
        """Capture completion announcements."""
        announcements.append(args)
        captured.update(
            {
                "key": args[0] if len(args) > 0 else kwargs.get("key"),
                "label": args[2] if len(args) > 2 else "",
                "voice": args[3] if len(args) > 3 else kwargs.get("voice"),
                "codex_home": args[4] if len(args) > 4 else kwargs.get("codex_home"),
                "project_name": args[5] if len(args) > 5 else "",
                "current_project_path": args[6] if len(args) > 6 else "",
                "task_description": args[7] if len(args) > 7 else "",
            }
        )
        captured.update(kwargs)

    monkeypatch.setattr(tracker, "announce_finish_once", fake_announce_finish_once)
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))

    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T11:59:59Z", "type": "turn_context", "payload": {"cwd": "/home/mk/projects/agent_command_center", "turn_id": "turn-1"}}))
    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T12:00:00Z", "type": "event_msg", "payload": {"type": "user_message", "message": "fix the tests"}}))
    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T12:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn-1"}}))
    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T12:00:02Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn-1"}}))

    assert captured == {}
    assert state["agents"]["codex-run"]["active_turn"] is False
    assert state["agents"]["codex-run"]["session_completion_pending_hook"] is True
    stale_args = type("Args", (), {"queue_id": "", "token": "codex-run", "turn_id": "turn-old", "status": 0})()
    assert tracker.cmd_turn_complete(stale_args) == 0
    assert announcements == []
    args = type("Args", (), {"queue_id": "", "token": "codex-run", "turn_id": "turn-1", "status": 0})()
    assert tracker.cmd_turn_complete(args) == 0
    assert len(announcements) == 1
    assert captured["label"] == "codex"
    assert captured["project_name"] == "Agent Command Center"
    assert captured["current_project_path"] == "/home/mk/projects/agent_command_center"
    assert captured["task_description"] == "fix the tests"
    assert "session_completion_pending_hook" not in state["agents"]["codex-run"]
    assert tracker.cmd_turn_complete(args) == 0
    assert len(announcements) == 1


def test_turn_complete_accepts_codex_agent_run_token(monkeypatch):
    """Direct Codex notify hooks should complete the active tracker token."""
    tracker = load_tracker_module()
    state = {
        "agents": {
            "codex-run": {
                "token": "codex-run",
                "kind": "codex",
                "label": "Agent Command Center instance 1",
                "agent_display": "Codex Agent",
                "cwd": "/home/mk/projects/agent_command_center",
                "project_path": "/home/mk/projects/agent_command_center",
                "project_name": "Agent Command Center",
                "task_description": "fix tts",
                "active_turn": True,
                "active_turn_id": "",
                "voice": "af_test",
                "codex_home": str(Path.home() / ".codex"),
                "model_name": "GPT-5.5",
            }
        },
        "qwen_queue": [],
        "settings": {},
    }
    captured = {}

    def fake_announce_finish_once(*args, **kwargs):
        """Capture completion announcements."""
        captured.update(
            {
                "key": args[1],
                "label": args[2],
                "task_description": args[7],
                "model_name": args[9],
            }
        )
        captured.update(kwargs)

    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "announce_finish_once", fake_announce_finish_once)

    args = type(
        "Args",
        (),
        {"queue_id": "", "token": "codex-run", "turn_id": "", "status": 0},
    )()
    assert tracker.cmd_turn_complete(args) == 0

    assert state["agents"]["codex-run"]["active_turn"] is False
    assert captured == {
        "key": "codex-run",
        "label": "codex",
        "task_description": "fix tts",
        "model_name": "GPT-5.5",
    }


def test_turn_complete_ignores_hook_before_prompt_start(monkeypatch):
    """A completion callback cannot finish a turn the prompt hook never started."""
    tracker = load_tracker_module()
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "label": "Agent Command Center instance 1",
        "agent_display": "Codex Agent",
        "cwd": "/home/mk/projects/agent_command_center",
        "project_name": "Agent Command Center",
        "active_turn": False,
        "active_turn_id": "",
        "voice": "af_test",
        "codex_home": str(Path.home() / ".codex"),
    }
    state = {"agents": {"codex-run": agent}, "qwen_queue": [], "settings": {}}
    announcements = []

    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(
        tracker, "announce_finish_once", lambda *args, **kwargs: announcements.append(args)
    )
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    args = type(
        "Args",
        (),
        {"queue_id": "", "token": "codex-run", "turn_id": "turn-before-start", "status": 0},
    )()
    assert tracker.cmd_turn_complete(args) == 0

    assert agent["active_turn"] is False
    assert "active_completed_at" not in agent
    assert announcements == []


def test_session_start_after_codex_hook_preserves_first_start(monkeypatch, tmp_path):
    """The JSONL watcher may identify a hook-started turn without resetting it."""
    tracker = load_tracker_module()
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "active_turn": True,
        "active_turn_id": "",
        "active_started_at": "2026-07-23T12:05:00+00:00",
    }
    state = {"agents": {"codex-run": agent}, "session_agent_tokens": {}}
    monkeypatch.setattr(tracker, "now", lambda: "2026-07-23T12:09:00+00:00")
    path = tmp_path / "rollout.jsonl"

    assert tracker.mark_agent_turn_started(state, agent, path, {"turn_id": "turn-1"}) is False
    assert agent["active_started_at"] == "2026-07-23T12:05:00+00:00"
    assert agent["active_turn_id"] == "turn-1"


def test_session_events_keep_their_bound_agent_when_cwds_match(tmp_path):
    """Two Codex windows in one checkout cannot stop each other's run."""
    tracker = load_tracker_module()
    path = tmp_path / "rollout.jsonl"
    state = {
        "agents": {
            "first": {"token": "first", "kind": "codex", "cwd": "/repo"},
            "second": {"token": "second", "kind": "codex", "cwd": "/repo"},
        },
        "session_agent_tokens": {str(path): "first"},
    }
    assert tracker.best_agent_for_session(state, path, "/repo")["token"] == "first"


def test_rate_limit_stops_only_the_blocked_codex_account(monkeypatch):
    """A quota block ends an unbound turn once without touching other logins.

    Parameters: monkeypatch - injected dependency overrides.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    agents = {
        "healthy": {
            "token": "healthy", "kind": "codex", "codex_instance": "1",
            "active_turn": True, "active_turn_id": "turn-a",
        },
        "blocked": {
            "token": "blocked", "kind": "codex", "codex_instance": "2",
            "active_turn": True, "active_turn_id": "",
        },
    }
    state = {"agents": agents}
    events = []
    monkeypatch.setattr(tracker, "append_log", events.append)
    status = {
        "clis": {"codex": {"enabled": True, "instances": [
            {"id": 1, "selected": True, "windows": [{
                "label": "5h", "used_percent": 40.0, "resets_at": 2_000_000,
            }]},
            {"id": 2, "windows": [{
                "label": "5h", "used_percent": 100.0, "resets_at": 2_000_000,
            }]},
        ]}}
    }

    assert tracker.stop_rate_limited_turns(state, status=status, at=1_000_000) == 1
    assert agents["healthy"]["active_turn"] is True
    assert agents["blocked"]["active_turn"] is False
    assert agents["blocked"]["active_turn_id"] == ""
    assert agents["blocked"]["active_completed_at"]
    assert tracker.stop_rate_limited_turns(state, status=status, at=1_000_001) == 0
    assert len(events) == 1
    print(None)


def test_turn_complete_announces_every_prompt_of_a_session(monkeypatch, tmp_path):
    """Interactive sessions key finish dedupe on the token, so a new turn must
    re-arm it: the 2nd and 3rd prompts of the same session announce again while
    duplicate notify bursts for one turn stay deduplicated."""
    tracker = load_tracker_module()
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "label": "Agent Command Center instance 1",
        "agent_display": "Codex Agent",
        "cwd": "/home/mk/projects/agent_command_center",
        "project_path": "/home/mk/projects/agent_command_center",
        "project_name": "Agent Command Center",
        "task_description": "fix tts",
        "active_turn": True,
        "active_turn_id": "",
        "voice": "af_test",
        "codex_home": str(Path.home() / ".codex"),
        "model_name": "GPT-5.5",
    }
    state = {"agents": {"codex-run": agent}, "qwen_queue": [], "settings": {}}
    played = []

    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "announce_finish_async", lambda *a, **k: played.append(a))
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *a, **k: "")
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    args = type("Args", (), {"queue_id": "", "token": "codex-run", "status": 0})()
    session_path = tmp_path / "rollout.jsonl"

    assert tracker.cmd_turn_complete(args) == 0
    assert len(played) == 1

    # Duplicate notify burst for the same turn must stay silent.
    assert tracker.cmd_turn_complete(args) == 0
    assert len(played) == 1

    # 2nd prompt: the session watcher marks a new turn, re-arming the dedupe.
    assert tracker.mark_agent_turn_started(state, agent, session_path, {"turn_id": "turn-2"})
    assert tracker.cmd_turn_complete(args) == 0
    assert len(played) == 2

    # 3rd prompt behaves the same.
    assert tracker.mark_agent_turn_started(state, agent, session_path, {"turn_id": "turn-3"})
    assert tracker.cmd_turn_complete(args) == 0
    assert len(played) == 3


def test_turn_complete_ignores_stale_turn_id(monkeypatch):
    """A delayed Stop hook cannot complete the newer active prompt."""
    tracker = load_tracker_module()
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "label": "Agent Command Center instance 1",
        "agent_display": "Codex Agent",
        "active_turn": True,
        "active_turn_id": "turn-new",
        "voice": "af_test",
        "codex_home": str(Path.home() / ".codex"),
    }
    state = {"agents": {"codex-run": agent}, "qwen_queue": [], "settings": {}}
    announcements = []

    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(
        tracker, "announce_finish_once", lambda *args, **kwargs: announcements.append(args)
    )
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    args = type(
        "Args",
        (),
        {"queue_id": "", "token": "codex-run", "turn_id": "turn-old", "status": 0},
    )()
    assert tracker.cmd_turn_complete(args) == 0

    assert agent["active_turn"] is True
    assert agent["active_turn_id"] == "turn-new"
    assert announcements == []


def test_turn_start_rearms_claude_finish_announcements(monkeypatch):
    """Claude sessions have no session watcher, so the notify hook forwards
    turn-start: every submitted prompt must speak start and re-arm the matching
    Stop announcement, including the first prompt after silent registration."""
    tracker = load_tracker_module()
    agent = {
        "token": "claude-run",
        "kind": "claude",
        "label": "Phrase automation instance 1",
        "agent_display": "Claude Agent",
        "cwd": "/home/mk/projects/phrase_automation",
        "project_path": "/home/mk/projects/phrase_automation",
        "project_name": "Phrase automation",
        "task_description": "fix tts",
        "active_turn": False,
        "active_turn_id": "",
        "voice": "af_test",
        "codex_home": str(Path.home() / ".claude"),
        "model_name": "Claude Fable 5",
    }
    state = {"agents": {"claude-run": agent}, "qwen_queue": [], "settings": {}}
    finishes = []
    starts = []

    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "announce_finish_async", lambda *a, **k: finishes.append(a))
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda a: starts.append(a))
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *a, **k: "")
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    start_args = type(
        "Args", (), {"token": "claude-run", "turn_id": "turn-1", "prompt": "first"}
    )()
    complete_args = type(
        "Args",
        (),
        {"queue_id": "", "token": "claude-run", "turn_id": "turn-1", "status": 0},
    )()

    # Registration is silent; the first real prompt hook owns the start speech.
    assert tracker.cmd_turn_start(start_args) == 0
    assert len(starts) == 1
    assert tracker.cmd_turn_complete(complete_args) == 0
    assert len(finishes) == 1

    # Re-fired Stop for the same turn (e.g. a blocking /goal hook) stays quiet.
    assert tracker.cmd_turn_complete(complete_args) == 0
    assert len(finishes) == 1

    # 2nd prompt: turn-start speaks a follow-up start and re-arms the finish.
    start_args.turn_id = "turn-2"
    start_args.prompt = "second"
    complete_args.turn_id = "turn-2"
    assert tracker.cmd_turn_start(start_args) == 0
    assert len(starts) == 2
    assert tracker.cmd_turn_complete(complete_args) == 0
    assert len(finishes) == 2

    # Unknown tokens are ignored without touching announcements.
    unknown_args = type("Args", (), {"token": "missing", "turn_id": "turn-3", "prompt": ""})()
    assert tracker.cmd_turn_start(unknown_args) == 0
    assert len(starts) == 2


def test_codex_session_events_supply_start_speech_when_hook_is_absent(monkeypatch, tmp_path):
    """Announce real Codex rollout starts once when the hook is absent.

    Parameters: monkeypatch - isolated tracker side effects; tmp_path - isolated rollout location.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    agent = {
        "token": "codex-run",
        "kind": "codex",
        "label": "Agent Command Center instance 1",
        "agent_display": "Codex Agent",
        "cwd": str(tmp_path),
        "project_name": "Agent Command Center",
        "active_turn": False,
        "active_turn_id": "",
        "voice": "af_test",
        "codex_home": str(Path.home() / ".codex"),
        "model_name": "GPT-5.5",
    }
    state = {"agents": {"codex-run": agent}, "qwen_queue": [], "settings": {}}
    spawned = []
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda args, **kwargs: spawned.append(args))
    monkeypatch.setattr(tracker, "append_log", lambda message: None)
    session_path = tmp_path / "rollout.jsonl"

    # The session event can claim speech before UserPromptSubmit arrives.
    tracker.announce_prompt_started(state, session_path, {"cwd": str(tmp_path), "turn_id": "turn-1"})
    assert agent["active_turn"] is True
    assert len(spawned) == 1

    # The first turn completes, then the user submits a follow-up prompt.
    tracker.mark_agent_turn_completed(state, agent, session_path, {})
    tracker.announce_prompt_started(state, session_path, {"cwd": str(tmp_path), "turn_id": "turn-2"})
    assert agent["active_turn_id"] == "turn-2"
    assert len(spawned) == 2

    # A replayed event for the same turn stays silent.
    tracker.announce_prompt_started(state, session_path, {"cwd": str(tmp_path), "turn_id": "turn-2", "announced_turn_id": "turn-2"})
    assert len(spawned) == 2
    print(None)


def test_turn_input_tracks_only_current_requests(monkeypatch, tmp_path):
    """Keep waiting until every current request is answered and ignore stale answers.
    Parameters: monkeypatch - isolated tracker bindings; tmp_path - temporary workflow location.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    agent = dict(kind="opencode", active_turn=True, active_turn_id="current", feature_key="feature")
    state = {"agents": {"owner": agent}}
    updates = []
    monkeypatch.setattr(tracker, "locked_state", locked_state_stub(state))
    monkeypatch.setattr(tracker, "get_session", lambda _: {"launch_env": {"ACC_FEATURE_KEY": "feature"}})
    monkeypatch.setattr(tracker, "workflow_request_source", lambda _: tmp_path)
    monkeypatch.setattr(tracker, "update_workflow_recovery", lambda path, **kw: updates.append((path, kw)))
    for event, turn, request, remaining in [
        ("waiting", "current", "one", {"one"}),
        ("waiting", "current", "two", {"one", "two"}),
        ("answered", "old", "one", {"one", "two"}),
        ("answered", "current", "one", {"two"}),
        ("answered", "current", "two", set()),
    ]:
        assert tracker.main(["turn-input", event, "--token", "owner", "--turn-id", turn,
                             "--request-id", request]) == 0, (event, turn, request)
        assert agent["opencode_input_requests"] == dict.fromkeys(remaining, True), (event, turn, request)
    assert updates == [(tmp_path, dict(turn_id="current", awaiting_input=value))
                       for value in (True, True, True, False)]
    print(None)
