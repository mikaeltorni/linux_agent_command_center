"""Tests for phrase_automation commit mark-done integration."""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TRACKER_PATH = SCRIPTS / "codex-agent-tracker"


def load_tracker_module(name: str = "codex_agent_tracker_phrase_commit"):
    """Load the codex-agent-tracker module under a unique name."""
    sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader(name, str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def load_phrase_automation_module(name: str = "tracker_phrase_automation"):
    """Load the phrase_automation integration helper module."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / "tracker_phrase_automation.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def phrase_mod():
    return load_phrase_automation_module()


@pytest.fixture
def tracker():
    return load_tracker_module()


def test_is_exact_commit_message_matrix(phrase_mod):
    assert phrase_mod.is_exact_commit_message("commit")
    assert phrase_mod.is_exact_commit_message("  commit  ")
    assert not phrase_mod.is_exact_commit_message("comit")
    assert not phrase_mod.is_exact_commit_message("commit this")
    assert not phrase_mod.is_exact_commit_message("")


def test_should_mark_requires_linkage(phrase_mod):
    linked = {"phrase_automation_note_id": "note-1"}
    assert phrase_mod.should_mark_phrase_automation_note_done(linked, "commit")
    assert not phrase_mod.should_mark_phrase_automation_note_done(linked, "comit")
    assert not phrase_mod.should_mark_phrase_automation_note_done({}, "commit")


def test_maybe_mark_invokes_pa_once_for_linked_commit(phrase_mod):
    calls: list[list[str]] = []

    def runner(argv):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    agent = {
        "phrase_automation_note_id": "note-abc",
        "phrase_automation_notes_file": "/tmp/notes.json",
    }
    assert phrase_mod.maybe_mark_phrase_automation_note_done(
        agent, "commit", runner=runner, log=lambda _msg: None
    )
    assert len(calls) == 1
    assert calls[0][-4:] == ["--id", "note-abc", "--notes-file", "/tmp/notes.json"]
    assert "mark-in-progress-done" in calls[0]


def test_maybe_mark_skips_comit_and_unlinked(phrase_mod):
    calls: list[list[str]] = []

    def runner(argv):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    linked = {
        "phrase_automation_note_id": "note-abc",
        "phrase_automation_notes_file": "/tmp/notes.json",
    }
    assert not phrase_mod.maybe_mark_phrase_automation_note_done(
        linked, "comit", runner=runner
    )
    assert not phrase_mod.maybe_mark_phrase_automation_note_done({}, "commit", runner=runner)
    assert calls == []


def test_cmd_start_persists_phrase_automation_linkage(monkeypatch, tracker):
    monkeypatch.setenv("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID", "linked-note")
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", "/tmp/notes.json")
    state = {"agents": {}}

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_start_async", lambda *args, **kwargs: None)

    tracker.cmd_start(
        argparse.Namespace(
            token="tok-1",
            label="Agent",
            kind="codex",
            pid=1234,
            cwd="/repo",
            command="ca test",
            voice="",
            codex_home="",
            lmstudio_model="",
            model_name="",
            project_path="/repo",
            project_name="Repo",
            completion_message="",
            feature_key="",
            instance_number="",
            agent_display="",
            queue_id="",
            followup_chain="",
            kitty_window_id="",
            terminal_device="",
            quiet=True,
        )
    )
    stored = state["agents"]["tok-1"]
    assert stored["phrase_automation_note_id"] == "linked-note"
    assert stored["phrase_automation_notes_file"] == "/tmp/notes.json"


def test_user_message_commit_marks_linked_note(monkeypatch, tracker, tmp_path):
    calls: list[tuple[str, str]] = []

    def fake_mark(agent, message, *, runner=None, log=None):
        note_id = (agent.get("phrase_automation_note_id") or "").strip()
        if note_id and (message or "").strip() == "commit":
            calls.append((note_id, message))
            return True
        return False

    monkeypatch.setattr(tracker, "maybe_mark_phrase_automation_note_done", fake_mark)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)

    path = tmp_path / "rollout.jsonl"
    state = {
        "agents": {
            "codex-run": {
                "token": "codex-run",
                "kind": "codex",
                "cwd": "/project",
                "phrase_automation_note_id": "note-1",
                "phrase_automation_notes_file": str(tmp_path / "notes.json"),
            }
        },
        "session_context": {str(path): {"cwd": "/project"}},
    }
    line = json.dumps(
        {
            "timestamp": "2026-06-10T12:00:00Z",
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "commit"},
        }
    )
    tracker.process_session_line(state, path, line)
    assert calls == [("note-1", "commit")]

    calls.clear()
    line_comit = json.dumps(
        {
            "timestamp": "2026-06-10T12:00:01Z",
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "comit"},
        }
    )
    tracker.process_session_line(state, path, line_comit)
    assert calls == []


def test_turn_start_commit_marks_linked_note(monkeypatch, tracker):
    calls: list[tuple[str, str]] = []

    def fake_mark(agent, message, *, runner=None, log=None):
        if message == "commit" and agent.get("phrase_automation_note_id"):
            calls.append((agent["phrase_automation_note_id"], message))
            return True
        return False

    monkeypatch.setattr(tracker, "maybe_mark_phrase_automation_note_done", fake_mark)
    state = {
        "agents": {
            "claude-run": {
                "token": "claude-run",
                "kind": "claude",
                "label": "Claude",
                "phrase_automation_note_id": "note-2",
                "phrase_automation_notes_file": "/tmp/notes.json",
            }
        }
    }

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_prompt_start_async", lambda *args, **kwargs: None)

    tracker.cmd_turn_start(argparse.Namespace(token="claude-run", prompt="commit"))
    assert calls == [("note-2", "commit")]

    calls.clear()
    tracker.cmd_turn_start(argparse.Namespace(token="claude-run", prompt="comit"))
    assert calls == []