"""test_agent_tracker_runtime checks: feature_key scenarios (split from tests/test_agent_tracker_runtime.py)."""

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


def test_launch_feature_key_is_process_stable_and_never_inherited(monkeypatch):
    """One key per launcher process, exported for wrappers and hooks.

    A launcher run from inside another tracked agent (e.g. via a shell tool)
    inherits the parent's CODEX_AGENT_FEATURE_KEY; reusing it would let the
    child's title replace the parent's spoken finish label, so a fresh key must
    always be minted and re-exported.
    """
    monkeypatch.setenv("CODEX_AGENT_FEATURE_KEY", "parent-agents-key")
    tracker = load_tracker_module()

    key = tracker.launch_feature_key()

    assert key and key != "parent-agents-key"
    assert tracker.launch_feature_key() == key
    assert os.environ["CODEX_AGENT_FEATURE_KEY"] == key


def test_agent_metadata_env_exports_the_launch_feature_key(monkeypatch):
    """Launched agents receive the launcher's feature key in their environment."""
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("codex", "/repo", "Repo", 1)

    assert env["CODEX_AGENT_FEATURE_KEY"] == tracker.launch_feature_key()


def test_agent_metadata_env_persists_phrase_automation_session_link(monkeypatch):
    """Wrapped-session registry metadata keeps the stable in-progress note id."""
    monkeypatch.setenv("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID", "note-42")
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", "/repo/.notes-session/notes.json")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("codex", "/repo", "Repo", 1)

    assert env["PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID"] == "note-42"
    assert env["PHRASE_AUTOMATION_NOTES_FILE"] == "/repo/.notes-session/notes.json"


def test_cmd_start_records_the_feature_key_from_the_launch_environment(monkeypatch):
    """Wrapper `start` calls inherit and persist the launch feature key."""
    tracker = load_tracker_module()
    state = {"agents": {}}

    @contextmanager
    def fake_locked_state():
        """Provide the in-memory tracker state used by cmd_start."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_start_async", lambda *a, **k: None)
    monkeypatch.setenv("CODEX_AGENT_FEATURE_KEY", "launch-env-key")

    tracker.cmd_start(
        argparse.Namespace(
            token="run-1",
            label="Repo instance 1",
            kind="codex",
            pid=12345,
            cwd="/repo",
            command="codex",
            voice="af_test",
            codex_home="/tmp/.codex",
            lmstudio_model="",
            model_name="",
            project_path="/repo",
            project_name="Repo",
            completion_message="",
            feature_key="",
            instance_number="1",
            codex_instance="2",
            agent_display="",
            queue_id="",
            followup_chain="",
            kitty_window_id="",
            terminal_device="",
            quiet=True,
        )
    )

    assert state["agents"]["run-1"]["feature_key"] == "launch-env-key"
    assert state["agents"]["run-1"]["codex_instance"] == "2"


def test_finish_announcement_uses_its_own_session_label_not_a_later_launch(monkeypatch):
    """Regression: a finish spoke the label a later concurrent launch stored.

    Two sessions in the same project: the first launch caches its label under
    its own feature key, then a second launch overwrites the legacy
    project-wide label. The first session's finish must still speak its own
    task, not the second launch's.
    """
    tracker = load_tracker_module()
    project = "/repo/phrase_automation"
    tracker.store_project_feature_label(project, "Auto reconnect keyboard", "launch-A")
    tracker.store_project_feature_label(project, "Preserve completed task data")
    forwarded = {}

    def fake_async(label, voice, codex_home, project_name, current_project_path, task_description, **kwargs):
        """Capture the completion message handed to the async announcer."""
        forwarded["completion_message"] = kwargs.get("completion_message", "")

    monkeypatch.setattr(tracker, "announce_finish_async", fake_async)

    tracker.announce_finish_once(
        {"finish_announcements": {}},
        "token-A",
        "Codex",
        "af_test",
        str(Path.home() / ".codex"),
        project_name="Phrase automation",
        current_project_path=project,
        feature_key="launch-A",
    )

    assert forwarded["completion_message"] == (
        "Project Phrase automation done with Auto reconnect keyboard"
    )


def test_finish_with_a_feature_key_never_reads_the_project_wide_label(monkeypatch):
    """A keyed session with no stored label falls back to generic wording.

    Reading the project-wide label here would resurrect the misattribution bug:
    that label may belong to any concurrent session in the same project.
    """
    tracker = load_tracker_module()
    project = "/repo/phrase_automation"
    tracker.store_project_feature_label(project, "Preserve completed task data")
    forwarded = {}

    def fake_async(label, voice, codex_home, project_name, current_project_path, task_description, **kwargs):
        """Capture the completion message handed to the async announcer."""
        forwarded["completion_message"] = kwargs.get("completion_message", "")

    monkeypatch.setattr(tracker, "announce_finish_async", fake_async)

    tracker.announce_finish_once(
        {"finish_announcements": {}},
        "token-B",
        "Codex",
        "af_test",
        str(Path.home() / ".codex"),
        project_name="Phrase automation",
        current_project_path=project,
        feature_key="launch-B",
    )

    assert forwarded["completion_message"] == ""
