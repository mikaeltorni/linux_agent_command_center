"""test_agent_tracker_runtime checks: finish_speech scenarios (split from tests/test_agent_tracker_runtime.py)."""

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


@pytest.mark.parametrize("agent_env", [
    {"TMUX": "/tmp/test-tmux/default,10,0", "TMUX_PANE": "%7", "WINDOWID": "200", "DISPLAY": ":1"},
    {"WINDOWID": "200", "DISPLAY": ":1"},
    {},
])
def test_async_speech_uses_agent_terminal_context_not_monitor(monkeypatch, agent_env):
    """The monitor's pane/window must never be passed as the agent's identity."""
    tracker = load_tracker_module()
    monkeypatch.setenv("TMUX", "/tmp/monitor/default,20,0")
    monkeypatch.setenv("TMUX_PANE", "%99")
    monkeypatch.setenv("WINDOWID", "100")
    monkeypatch.setattr(tracker, "read_environ", lambda pid: dict(agent_env, PRIVATE_TOKEN="secret"))
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    calls = []
    monkeypatch.setattr(tracker.subprocess, "Popen", lambda argv, **kwargs: calls.append((argv, kwargs)))

    tracker.spawn_agent_tts(["announce", "--event", "start"], terminal_pid=123)

    env = calls[0][1]["env"]
    assert env.get("WINDOWID") == agent_env.get("WINDOWID")
    assert env.get("TMUX_PANE") == agent_env.get("TMUX_PANE")
    if agent_env.get("TMUX"):
        assert env["TMUX"] == agent_env["TMUX"]
    elif not agent_env.get("WINDOWID"):
        assert env.get("TMUX")  # a missing target must resolve as unknown
    else:
        assert "TMUX" not in env
    assert "PRIVATE_TOKEN" not in env


def test_prompt_start_speech_carries_tracked_agent_pid(monkeypatch):
    """Resolve the target terminal and preserve the tracker’s start claim.

    Parameters: monkeypatch - tracker side effects fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda argv, **kwargs: calls.append(kwargs))
    tracker.announce_prompt_start_async({"pid": 123, "voice": "af_test", "kind": "codex", "label": "Codex"})
    assert calls == [{"terminal_pid": 123, "playback_deduped": True}]
    print(None)


def test_finish_speech_carries_tracked_agent_pid(monkeypatch):
    """Resolve the target terminal and preserve the tracker’s finish claim.

    Parameters: monkeypatch - tracker side effects fixture.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda argv, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(tracker, "stored_completion_message", lambda *args: "Project demo done")
    tracker.announce_finish_once({}, "token", "Codex", "af_test", "/private/codex", terminal_pid=123)
    assert calls == [{"terminal_pid": 123, "playback_deduped": True}]
    print(None)


def test_tracker_finish_does_not_announce_on_wrapper_exit(monkeypatch):
    """Closing a tracked terminal cannot stand in for an end message hook."""
    tracker = load_tracker_module()
    state = {
        "agents": {
            "run-1": {
                "token": "run-1",
                "kind": "codex",
                "label": "Example Project instance 1",
                "agent_display": "Codex Agent",
                "cwd": "/home/mk/projects/agent_command_center",
                "project_path": "/home/mk/projects/agent_command_center",
                "project_name": "Agent Command Center",
                "task_description": "fix the tests",
                "voice": "af_test",
                "codex_home": str(Path.home() / ".codex"),
            }
        },
        "qwen_queue": [],
        "settings": {},
    }
    announcements = []

    @contextmanager
    def fake_locked_state():
        """Provide the tracked agent state used by cmd_finish."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *a, **k: announcements.append(a))

    result = tracker.cmd_finish(type("Args", (), {"token": "run-1", "status": 0, "quiet": True})())

    assert result == 0
    assert state["agents"] == {}
    assert announcements == []


def test_tracker_finish_ignores_stored_completion_message_without_hook(monkeypatch):
    """A saved completion message cannot make terminal exit speak."""
    tracker = load_tracker_module()
    state = {
        "agents": {
            "run-1": {
                "token": "run-1",
                "kind": "codex",
                "label": "Project X instance 1",
                "agent_display": "Codex Agent",
                "cwd": "/home/mk/projects/agent_command_center",
                "project_path": "/home/mk/projects/agent_command_center",
                "project_name": "Project X",
                "task_description": "",
                "active_turn": True,
                "voice": "af_test",
                "codex_home": str(Path.home() / ".codex"),
                "completion_message": "Project X commit complete",
            }
        },
        "qwen_queue": [],
        "settings": {},
    }
    spawned = []

    @contextmanager
    def fake_locked_state():
        """Provide the tracked agent state used by cmd_finish."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    monkeypatch.setattr(tracker, "spawn_agent_tts", lambda args: spawned.append(args))

    result = tracker.cmd_finish(type("Args", (), {"token": "run-1", "status": 0, "quiet": True})())

    assert result == 0
    assert spawned == []


def test_end_hook_can_announce_after_wrapper_exit(monkeypatch):
    """A background Stop worker may reach the tracker after the CLI exits."""
    tracker = load_tracker_module()
    agent = {
        "token": "run-1", "kind": "codex", "label": "Project X instance 1",
        "agent_display": "Codex Agent", "project_name": "Project X",
        "active_turn": True, "active_turn_id": "turn-1", "voice": "af_test",
        "codex_home": str(Path.home() / ".codex"),
    }
    state = {"agents": {"run-1": agent}, "qwen_queue": [], "settings": {}}
    announcements = []

    @contextmanager
    def fake_locked_state():
        """Share state across wrapper exit and the delayed hook."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "maybe_capture_wrapped_runtime_session_id", lambda *args: None)
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *args: announcements.append(args))

    assert tracker.cmd_finish(argparse.Namespace(token="run-1", status=0)) == 0
    assert announcements == []
    assert state["agents"] == {}
    args = argparse.Namespace(queue_id="", token="run-1", turn_id="turn-1", status=0)
    assert tracker.cmd_turn_complete(args) == 0
    assert len(announcements) == 1
    assert tracker.cmd_turn_complete(args) == 0
    assert len(announcements) == 1


def test_expired_retired_turn_cannot_announce(monkeypatch):
    """An absent background hook cannot leave an indefinitely speakable turn."""
    tracker = load_tracker_module()
    state = {
        "agents": {}, "qwen_queue": [],
        "retired_end_hook_agents": {
            "old-run": {
                "token": "old-run", "active_turn": True, "active_turn_id": "turn-1",
                "retired_at": "2000-01-01T00:00:00+00:00", "voice": "af_test",
            }
        },
    }
    announcements = []

    @contextmanager
    def fake_locked_state():
        """Supply an expired turn to the hook command."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_finish_once", lambda *args: announcements.append(args))
    args = argparse.Namespace(queue_id="", token="old-run", turn_id="turn-1", status=0)
    assert tracker.cmd_turn_complete(args) == 0
    assert state["retired_end_hook_agents"] == {}
    assert announcements == []


def test_announce_finish_once_reuses_stored_feature_label(monkeypatch):
    """ca/qa finishes speak the feature label the launch title cached.

    With no explicit completion message, the finish announcement reads the
    per-project label stored when the launch summarized the prompt, so the
    spoken feature matches the terminal title without a second OpenRouter call.
    """
    tracker = load_tracker_module()
    forwarded = {}

    monkeypatch.setattr(
        tracker,
        "read_project_feature_label",
        lambda project_path, feature_key="": "Fix window drag crash",
    )

    def fake_async(label, voice, codex_home, project_name, current_project_path, task_description, **kwargs):
        """Capture the completion message handed to the async announcer."""
        forwarded["completion_message"] = kwargs.get("completion_message", "")

    monkeypatch.setattr(tracker, "announce_finish_async", fake_async)

    tracker.announce_finish_once(
        {"finish_announcements": {}},
        "key-1",
        "Codex",
        "af_test",
        str(Path.home() / ".codex"),
        project_name="example",
        current_project_path="/repo/example",
        task_description="please fix the crash when dragging a window",
    )

    assert forwarded["completion_message"] == "Project example done with Fix window drag crash"


def test_announce_finish_once_explicit_message_wins_over_stored_label(monkeypatch):
    """An explicit completion message (e.g. commit flows) is never overridden."""
    tracker = load_tracker_module()
    forwarded = {}

    monkeypatch.setattr(
        tracker,
        "read_project_feature_label",
        lambda project_path, feature_key="": "Some cached feature",
    )

    def fake_async(label, voice, codex_home, project_name, current_project_path, task_description, **kwargs):
        """Capture the completion message handed to the async announcer."""
        forwarded["completion_message"] = kwargs.get("completion_message", "")

    monkeypatch.setattr(tracker, "announce_finish_async", fake_async)

    tracker.announce_finish_once(
        {"finish_announcements": {}},
        "key-2",
        "Codex",
        "af_test",
        str(Path.home() / ".codex"),
        project_name="Project X",
        current_project_path="/repo/example",
        completion_message="Project X commit complete",
    )

    assert forwarded["completion_message"] == "Project X commit complete"


def test_feature_labels_are_isolated_by_session_in_the_same_project(monkeypatch):
    """A later Claude prompt must not replace another session's finish label."""
    tracker = load_tracker_module()
    project = "/repo/installation_scripts"

    tracker.store_project_feature_label(project, "Remove dock favourite apps", "dock-session")
    tracker.store_project_feature_label(project, "Remove EasyEffects EQ preset", "eq-session")

    assert (
        tracker.read_project_feature_label(project, "dock-session")
        == "Remove dock favourite apps"
    )
    assert (
        tracker.read_project_feature_label(project, "eq-session")
        == "Remove EasyEffects EQ preset"
    )


def test_summarized_completion_uses_its_session_label_after_concurrent_prompt(monkeypatch):
    """Finish summaries resolve the label cached for their own Claude session."""
    tracker = load_tracker_module()
    project = "/repo/installation_scripts"
    external_calls = []
    monkeypatch.setattr(
        tracker,
        "external_kitty_description",
        lambda *args, **kwargs: external_calls.append((args, kwargs)) or None,
    )

    tracker.store_project_feature_label(project, "Remove dock favourite apps", "dock-session")
    tracker.store_project_feature_label(project, "Remove EasyEffects EQ preset", "eq-session")

    message = tracker.summarized_completion_message(
        "Installation scripts",
        "remove dock favourites",
        Path("/tmp/.claude"),
        project,
        "dock-session",
    )

    assert message == "Project Installation scripts done with Remove dock favourite apps"
    assert external_calls == []


def test_finish_tts_reuses_session_title_after_legacy_cache_ttl(monkeypatch, tmp_path):
    """A long-running session must keep speaking its initialization title."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    project = "/repo/installation_scripts"
    feature_key = "long-running-session"
    tracker.store_project_feature_label(
        project,
        "Keep the initialization title",
        feature_key,
    )
    label_path = tracker._project_feature_label_path(project, feature_key)
    expired = time.time() - tracker.FEATURE_LABEL_TTL_SECONDS - 1
    os.utime(label_path, (expired, expired))
    forwarded = {}

    def fake_async(*args, **kwargs):
        """Capture the completion message handed to the TTS subprocess."""
        forwarded["completion_message"] = kwargs.get("completion_message", "")

    monkeypatch.setattr(tracker, "announce_finish_async", fake_async)

    tracker.announce_finish_once(
        {"finish_announcements": {}},
        "turn-2",
        "Codex",
        "af_test",
        "/tmp/.codex",
        project_name="Installation scripts",
        current_project_path=project,
        task_description="summarize this later follow-up instead",
        feature_key=feature_key,
    )

    assert forwarded["completion_message"] == (
        "Project Installation scripts done with Keep the initialization title"
    )


def test_keyed_finish_never_summarizes_a_later_prompt_when_title_is_missing(monkeypatch):
    """Session TTS stays generic rather than generating a replacement title."""
    tracker = load_tracker_module()

    def _must_not_call(*args, **kwargs):
        """Fail if finish TTS tries to summarize the current follow-up prompt."""
        raise AssertionError("session finish must not generate a replacement title")

    monkeypatch.setattr(tracker, "read_project_feature_label", lambda *args: "")
    monkeypatch.setattr(tracker, "external_kitty_description", _must_not_call)

    assert tracker.summarized_completion_message(
        "Installation scripts",
        "latest follow-up prompt",
        Path("/tmp/.codex"),
        "/repo/installation_scripts",
        "long-running-session",
    ) == ""
