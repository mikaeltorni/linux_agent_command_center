"""test_agent_tracker_runtime checks: tts_cmds scenarios (split from tests/test_agent_tracker_runtime.py)."""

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


def test_cmd_voice_delegates_to_agent_tts(monkeypatch):
    """cmd_voice forwards the literal text/voice to the agent-tts engine."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    args = argparse.Namespace(text="codex ended", voice="af_sky", codex_home="/tmp", no_play=False)
    assert tracker.cmd_voice(args) == 0
    kind, engine_args, _ = calls[0]
    assert kind == "run" and engine_args[0] == "voice"
    assert engine_args[engine_args.index("--text") + 1] == "codex ended"
    assert engine_args[engine_args.index("--voice") + 1] == "af_sky"


def test_cmd_announce_delegates_to_agent_tts(monkeypatch):
    """cmd_announce forwards the announcement fields to the agent-tts engine."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    args = argparse.Namespace(
        label="claude",
        project_name="Example Project",
        event="start",
        project_path="",
        task_description="",
        completion_message="",
        model_name="",
        voice="af_sky",
        codex_home="/tmp",
    )
    assert tracker.cmd_announce(args) == 0
    kind, engine_args, _ = calls[0]
    assert kind == "run" and engine_args[0] == "announce"
    assert engine_args[engine_args.index("--event") + 1] == "start"
    assert engine_args[engine_args.index("--label") + 1] == "claude"
    assert engine_args[engine_args.index("--project-name") + 1] == "Example Project"


def test_start_registration_is_silent_until_prompt_hook(monkeypatch):
    """Registering a launcher must not claim work started before prompt submit."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    state = tracker.default_state()

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for the start registration."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    tracker.cmd_start(
        argparse.Namespace(
            token="ordering-test",
            label="Example Project instance 1",
            kind="codex",
            pid=1234,
            cwd="/repo",
            command="codex prompt",
            voice="af_bella",
            codex_home="/tmp/.codex",
            lmstudio_model="",
            model_name="GPT 5 point 5",
            project_path="/repo",
            project_name="Example Project",
            completion_message="",
            instance_number="1",
            agent_display="Codex Agent",
            queue_id="",
            followup_chain="",
            kitty_window_id="",
            terminal_device="",
            quiet=True,
        )
    )
    assert calls == []
    assert state["agents"]["ordering-test"]["active_turn"] is False


def test_clarify_parser_accepts_question_from_notify_hook():
    """The clarify subcommand must accept --question the notify hook passes."""
    tracker = load_tracker_module()
    args = tracker.parse_args(
        ["clarify", "--voice", "af_jessica", "--codex-home", "/tmp", "--question", "needs input"]
    )
    assert args.func is tracker.cmd_clarify
    assert args.question == "needs input"


def test_cmd_clarify_delegates_to_agent_tts(monkeypatch):
    """cmd_clarify forwards the clarification to the agent-tts engine."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    args = argparse.Namespace(voice="af_jessica", codex_home="/tmp", project_name="demo", project_path="")
    assert tracker.cmd_clarify(args) == 0
    assert calls[0][1][0] == "clarify"
    assert calls[0][1][calls[0][1].index("--project-name") + 1] == "demo"


def test_cmd_announce_refired_finish_dedups_without_resummarizing(monkeypatch):
    """A re-fired finish must not replay the chime nor re-run the summary.

    Regression: under a blocking Stop hook (e.g. a /goal condition) Claude Code
    re-fires Stop repeatedly. The finish summary is non-deterministic (a cache
    miss or model variation yields slightly different wording each call), so when
    the dedup signature was built from the summarized message the re-fires never
    matched — the voice looped and each replay re-ran the CPU-heavy Kokoro
    synthesis. Dedup must key on stable identity and run before the summary.
    """
    tracker = load_tracker_module()
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS", "300")
    calls = _capture_agent_tts(monkeypatch, tracker)
    state = {}

    @contextmanager
    def fake_locked_state():
        """Provide a shared in-memory state for the dedup helper."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

    summary_calls = {"count": 0}

    def varying_summary(project_name, task_description, codex_home, project_path):
        """Return a different feature label on every call (model nondeterminism)."""
        summary_calls["count"] += 1
        return f"Project {project_name} done with feature variant {summary_calls['count']}"

    monkeypatch.setattr(tracker, "summarized_completion_message", varying_summary)

    def finish_args():
        """Build a finish Namespace with no explicit completion message."""
        return argparse.Namespace(
            label="claude", project_name="demo", event="finish", project_path="/repo/demo",
            task_description="ship it", completion_message="", model_name="", voice="af_sky",
            codex_home="/tmp",
        )

    assert tracker.cmd_announce(finish_args()) == 0
    assert tracker.cmd_announce(finish_args()) == 0
    assert tracker.cmd_announce(finish_args()) == 0

    # The chime is spoken exactly once despite the varying summary, and the
    # expensive summary runs only for the utterance that is actually spoken.
    assert len(calls) == 1
    assert summary_calls["count"] == 1


def test_cmd_announce_distinct_claude_tasks_inside_dedup_window_both_speak(monkeypatch):
    """Different Claude turns must not be mistaken for re-fired Stop hooks.

    Claude Code commonly completes multiple prompts in the same project within
    five minutes.  The hook deduplication window should suppress repeated Stop /
    SubagentStop delivery for one prompt, while allowing a later prompt to
    produce its own finish announcement.
    """
    tracker = load_tracker_module()
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS", "300")
    calls = _capture_agent_tts(monkeypatch, tracker)
    state = {}

    @contextmanager
    def fake_locked_state():
        """Provide a shared in-memory state for the dedup helper."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "summarized_completion_message",
        lambda project, task, home, path: f"Project {project} done with {task}",
    )

    def finish_args(task_description):
        """Build one Claude finish event for ``task_description``."""
        return argparse.Namespace(
            label="claude", project_name="demo", event="finish", project_path="/repo/demo",
            task_description=task_description, completion_message="", model_name="",
            voice="af_sky", codex_home="/tmp",
        )

    assert tracker.cmd_announce(finish_args("first task")) == 0
    assert tracker.cmd_announce(finish_args("second task")) == 0

    assert len(calls) == 2
    assert [
        engine_args[engine_args.index("--task-description") + 1]
        for _, engine_args, _ in calls
    ] == ["first task", "second task"]


def test_cmd_announce_degrades_without_engine(monkeypatch):
    """A missing agent-tts engine must not fail the announcement command."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: False)
    args = argparse.Namespace(
        label="codex", project_name="X", event="start", project_path="",
        task_description="", completion_message="", model_name="", voice="af_sky", codex_home="/tmp",
    )
    assert tracker.cmd_announce(args) == 0


def test_cmd_silent_delegates_to_agent_tts(monkeypatch):
    """cmd_silent forwards the action to the engine with inherited output."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    assert tracker.cmd_silent(_silent_args("on")) == 0
    kind, engine_args, kwargs = calls[0]
    assert kind == "run" and engine_args[:2] == ["silent", "on"]
    assert kwargs.get("inherit_output") is True


def test_cmd_speed_delegates_to_agent_tts(monkeypatch):
    """cmd_speed forwards the value (or status) to the engine."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    assert tracker.cmd_speed(argparse.Namespace(value=None)) == 0
    assert calls[0][1] == ["speed"]
    assert tracker.cmd_speed(argparse.Namespace(value="1.25")) == 0
    assert calls[1][1] == ["speed", "1.25"]


def test_cmd_volume_delegates_to_agent_tts(monkeypatch):
    """cmd_volume forwards the value (or status) to the engine."""
    tracker = load_tracker_module()
    calls = _capture_agent_tts(monkeypatch, tracker)
    assert tracker.cmd_volume(argparse.Namespace(value=None)) == 0
    assert calls[0][1] == ["volume"]
    assert tracker.cmd_volume(argparse.Namespace(value="80%")) == 0
    assert calls[1][1] == ["volume", "80%"]


def test_announce_recently_spoken_suppresses_refired_hook(monkeypatch):
    """A re-fired Stop/SessionStart hook must not replay the identical clip."""
    tracker = load_tracker_module()
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS", "300")
    state = {}

    @contextmanager
    def fake_locked_state():
        """Provide a shared in-memory state for the dedup helper."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

    text = "Project demo done with Fix TTS on workspace 4"
    # First utterance speaks; an identical repeat within the window is suppressed.
    assert tracker.announce_recently_spoken("finish", "demo", text) is False
    assert tracker.announce_recently_spoken("finish", "demo", text) is True
    # A different feature label, or a different event, is a distinct announcement.
    assert tracker.announce_recently_spoken("finish", "demo", "Project demo done with Other") is False
    assert tracker.announce_recently_spoken("start", "demo", text) is False


def test_announce_recently_spoken_disabled_with_zero_window(monkeypatch):
    """A zero dedup window disables suppression entirely."""
    tracker = load_tracker_module()
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS", "0")
    state = {}

    @contextmanager
    def fake_locked_state():
        """Provide a shared in-memory state for the dedup helper."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

    text = "Project demo done with Fix TTS on workspace 4"
    assert tracker.announce_recently_spoken("finish", "demo", text) is False
    assert tracker.announce_recently_spoken("finish", "demo", text) is False


def test_warning_for_status_only_for_billing_failures():
    """Spoken warnings exist for the two billing failures and nothing else.

    The summarizer itself moved to linux_kitty_terminal_description; the spoken
    billing-warning orchestration stays in the tracker, so it is tested here.
    """
    tracker = load_tracker_module()
    assert tracker.warning_for_status(tracker.STATUS_OK) is None
    assert tracker.warning_for_status("error") is None
    rate = tracker.warning_for_status(tracker.STATUS_RATE_LIMITED)
    credits = tracker.warning_for_status(tracker.STATUS_OUT_OF_CREDITS)
    assert rate is not None and credits is not None
    assert rate[0] != credits[0]  # distinct spoken text per failure
    assert rate[1] == credits[1] == tracker.DEFAULT_WARNING_VOICE


def test_warning_voice_default_and_override(monkeypatch):
    """The warning voice is an unused American female voice and env-overridable."""
    tracker = load_tracker_module()
    already_used = {"af_bella", "af_heart", "af_sarah", "af_sky"}
    monkeypatch.delenv("OPENROUTER_WARNING_VOICE", raising=False)
    assert tracker.DEFAULT_WARNING_VOICE.startswith("af_")
    assert tracker.DEFAULT_WARNING_VOICE not in already_used
    assert tracker.warning_voice() == tracker.DEFAULT_WARNING_VOICE
    monkeypatch.setenv("OPENROUTER_WARNING_VOICE", "af_custom")
    assert tracker.warning_voice() == "af_custom"


def test_codex_voice_default_is_unused_energetic_female(monkeypatch, tmp_path):
    """The codex default voice is an energetic female voice no other harness uses.

    Parameters: monkeypatch - environment patcher; tmp_path - isolated home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}, tmp_path={tmp_path}")
    tracker = load_tracker_module()
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("ATTS_VOICE", "ATTS_CODEX_VOICE", "CODEX_TTS_VOICE", "CODEX__TTS_VOICE"):
        monkeypatch.delenv(name, raising=False)
    already_used = {"af_heart", "af_sky", "af_nova", "af_kore", "af_jessica", "af_sarah", "af_alloy"}
    assert tracker.voice_for_kind("codex", {}) == "af_aoede"
    assert "af_aoede" not in already_used
    # The default must exist in voices-v1.0.bin; an unknown voice makes the
    # engine skip Kokoro and fall back to the robotic desktop synthesizer.
    supported_american_female = {
        "af_alloy", "af_aoede", "af_bella", "af_heart", "af_jessica",
        "af_kore", "af_nicole", "af_nova", "af_river", "af_sarah", "af_sky",
    }
    assert "af_aoede" in supported_american_female
    print(None)


def test_tts_delegation_pronounces_numeric_dots(monkeypatch):
    """Pronounce decimal versions in synchronous and detached speech.

    Parameters: monkeypatch - substitute the TTS engine process.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    monkeypatch.setattr(tracker.subprocess, "run", lambda argv, **kwargs: calls.append(argv[1:]) or argparse.Namespace(returncode=0))
    monkeypatch.setattr(tracker.subprocess, "Popen", lambda argv, **kwargs: calls.append(argv[1:]))

    announce = ["announce", "--model-name", "GPT 6.2 Sol"]
    tracker.run_agent_tts(announce)
    tracker.spawn_agent_tts(["voice", "--no-play", "--text", "GPT 6.2 Sol. Done."])
    assert calls == [
        ["announce", "--model-name", "GPT 6 point 2 Sol"],
        ["voice", "--no-play", "--text", "GPT 6 point 2 Sol. Done."],
    ]
    assert announce[-1] == "GPT 6.2 Sol"
    print(None)
