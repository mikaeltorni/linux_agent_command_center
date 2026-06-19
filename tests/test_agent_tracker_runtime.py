#!/usr/bin/env python3
"""Tests for Agent Command Center tracker runtime helpers.

Components:
  - load_tracker_module(): Imports the executable tracker script as a module.
  - test_agent_metadata_env_uses_codex_agent_display(): Verifies command labels.

These tests exercise pure helper behavior only; they do not launch agents or
touch the user's installed tracker state.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
from contextlib import redirect_stdout, contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path

import tracker_project_context


ROOT = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT / "scripts" / "codex-agent-tracker"


class _TtyStdin:
    """Small stdin stub for tests that exercise TTY-only command branches."""

    def isatty(self) -> bool:
        """Return True so tracker command handlers take their interactive path."""
        return True


def load_tracker_module():
    """Import the executable tracker script for direct helper testing.

    Returns:
        Loaded Python module object for scripts/codex-agent-tracker.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_runtime", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_runtime", loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_agent_metadata_env_uses_codex_agent_display(monkeypatch):
    """Codex runtime launches should announce as Codex Agent by default."""
    monkeypatch.setenv("CODEX_TTS_VOICE", "af_test")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env(
        "codex",
        "/repo",
        "Example Project",
        3,
    )

    assert env["CODEX_AGENT_DISPLAY"] == "Codex Agent"
    assert env["CODEX_AGENT_LABEL"] == "Example Project instance 3"
    assert env["CODEX__TTS_VOICE"] == "af_test"
    assert "CODEX_AGENT_WORKSPACE" not in env


def test_agent_metadata_env_uses_kilo_agent_display_and_voice(monkeypatch):
    """Kilo runtime launches should announce with the configured Kilo voice."""
    monkeypatch.setenv("KILO_TTS_VOICE", "af_kilo")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env(
        "kilo",
        "/repo",
        "Example Project",
        1,
    )

    assert env["CODEX_AGENT_DISPLAY"] == "Kilo Agent"
    assert env["CODEX_AGENT_LABEL"] == "Example Project instance 1"
    assert env["CODEX__TTS_VOICE"] == "af_kilo"


def test_voice_label_uses_short_runtime_names():
    """TTS labels should announce short runtime names without project or Agent suffixes."""
    tracker = load_tracker_module()

    assert tracker.voice_label("Codex Agent", "Example Project instance 1", "codex") == "codex"
    assert tracker.voice_label("Kilo Agent", "Example Project instance 1", "kilo") == "kilo"
    assert tracker.voice_label("Local", "Example Project instance 1", "qwen") == "Local"


def test_launch_agent_attaches_completion_message_to_runtime_env(monkeypatch):
    """Launch environments should include completion text for TTS on finish."""
    monkeypatch.setenv("CODEX_TTS_VOICE", "af_test")
    tracker = load_tracker_module()
    launched_envs = []
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example_project")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

    def fake_agent_metadata_env(*args):
        """Capture the base runtime metadata returned by agent_metadata_env."""
        return {"CODEX_AGENT_DISPLAY": "Codex Agent"}

    def fake_exec_agent_command(kind, path, env, command):
        """Capture launch environment without replacing this process."""
        launched_envs.append(env.copy())
        return 127

    monkeypatch.setattr(tracker, "agent_metadata_env", fake_agent_metadata_env)
    monkeypatch.setattr(tracker, "exec_agent_command", fake_exec_agent_command)

    result = tracker.launch_agent(
        "codex",
        "fix tests",
        completion_message="Project X commit complete",
    )

    assert result == 127
    assert launched_envs[0]["CODEX_AGENT_COMPLETION_MESSAGE"] == "Project X commit complete"


def test_project_announcement_text_overrides_runtime_label():
    """Tracked agents should speak the project name for both lifecycle events."""
    tracker = load_tracker_module()

    for label in ("Local", "codex", "kilo"):
        assert tracker.agent_announcement_text(label, "Example Project", "start") == "Project Example Project started"
        assert tracker.agent_announcement_text(label, "Example Project", "finish") == "Finished working on Project Example Project"


def test_project_announcement_text_falls_back_to_runtime_label():
    """Untracked direct sessions should retain the short runtime announcements."""
    tracker = load_tracker_module()

    assert tracker.agent_announcement_text("Local", "", "start") == "Local started"
    assert tracker.agent_announcement_text("codex", "", "finish") == "codex ended"


def test_project_announcement_text_uses_runtime_and_folder_for_finish():
    """Tracked completions should identify the runtime and current folder."""
    tracker = load_tracker_module()

    text = tracker.agent_announcement_text(
        "Local",
        "Agent Command Center",
        "finish",
        "/home/mk/projects/agent_command_center",
        "fix the tests",
    )
    assert text == "Local finished on agent_command_center"
    assert tracker.agent_announcement_text(
        "Local",
        "Agent Command Center",
        "finish",
        "/home/mk/projects/agent_command_center",
    ) == "Local finished on agent_command_center"


def test_clarify_announcement_text_is_project_focused_question():
    """Clarification questions mirror the project wording as an energetic ask."""
    tracker = load_tracker_module()

    assert (
        tracker.clarify_announcement_text("Example Project")
        == "Project Example Project needs your input. What should we do next?"
    )
    assert (
        tracker.clarify_announcement_text(
            "", "/home/mk/projects/agent_command_center"
        )
        == "Project agent_command_center needs your input. What should we do next?"
    )


def test_clarify_announcement_text_does_not_speak_prompt():
    """The raw driving prompt must never be spoken in the clarification."""
    tracker = load_tracker_module()

    text = tracker.clarify_announcement_text(
        "Mk",
        "/home/mk",
    )
    assert text == "Project Mk needs your input. What should we do next?"


def test_clarify_announcement_text_falls_back_without_project():
    """A clarification with no project still asks for input."""
    tracker = load_tracker_module()

    assert (
        tracker.clarify_announcement_text("", "")
        == "I need your input. What should we do next?"
    )


def test_launcher_finish_announcements_do_not_speak_prompt():
    """ca, ka, cca, and qa completions should use a short stable message."""
    tracker = load_tracker_module()
    cases = [
        ("codex", "Codex Agent", "codex finished on mk"),
        ("kilo", "Kilo Agent", "kilo finished on mk"),
        ("claude", "Claude Agent", "claude finished on mk"),
        ("qwen", "Local", "Local finished on mk"),
    ]

    for kind, agent_display, expected in cases:
        label = tracker.voice_label(agent_display, "mk instance 1", kind)
        assert tracker.agent_announcement_text(
            label,
            "Mk",
            "finish",
            "/home/mk",
            "read this entire prompt aloud",
        ) == expected


def test_tracker_finish_uses_current_folder_and_stored_task(monkeypatch):
    """Tracker finish events should carry project path and task description."""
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
    captured = {}

    @contextmanager
    def fake_locked_state():
        """Provide the tracked agent state used by cmd_finish."""
        yield state

    def fake_announce_finish_once(*args, **kwargs):
        """Capture the finish announcement arguments."""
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

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_finish_once", fake_announce_finish_once)

    result = tracker.cmd_finish(type("Args", (), {"token": "run-1", "status": 0, "quiet": True})())

    assert result == 0
    assert captured["label"] == "codex"
    assert captured["voice"] == "af_test"
    assert captured["project_name"] == "Agent Command Center"
    assert captured["current_project_path"] == "/home/mk/projects/agent_command_center"
    assert captured["task_description"] == "fix the tests"
    expected = tracker.agent_announcement_text(
        captured["label"],
        captured["project_name"],
        "finish",
        captured["current_project_path"],
        captured["task_description"],
    )
    assert expected == "codex finished on agent_command_center"


def test_tracker_finish_speaks_stored_completion_message(monkeypatch):
    """Finish announcements should use stored completion text when present."""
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
    captured = {}
    popen_calls = []

    @contextmanager
    def fake_locked_state():
        """Provide the tracked agent state used by cmd_finish."""
        yield state

    def fake_agent_announcement_text(
        label,
        project_name,
        event,
        current_project_path="",
        task_description="",
        completion_message="",
        model_name="",
    ):
        """Capture the announcement text generator arguments."""
        captured["announcement"] = {
            "label": label,
            "project_name": project_name,
            "event": event,
            "current_project_path": current_project_path,
            "task_description": task_description,
            "completion_message": completion_message,
            "model_name": model_name,
        }
        return completion_message or f"{label} {event}"

    def fake_popen(args, **kwargs):
        """Capture the voice subprocess request without running it."""
        popen_calls.append((args, kwargs))
        return object()

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "agent_announcement_text", fake_agent_announcement_text)
    monkeypatch.setattr(tracker.subprocess, "Popen", fake_popen)

    result = tracker.cmd_finish(type("Args", (), {"token": "run-1", "status": 0, "quiet": True})())

    expected = "Project X commit complete"
    assert result == 0
    assert captured["announcement"]["completion_message"] == expected
    assert popen_calls[0][0][4] == expected


def test_announce_finish_once_reuses_stored_feature_label(monkeypatch):
    """ca/qa/ka finishes speak the feature label the launch title cached.

    With no explicit completion message, the finish announcement reads the
    per-project label stored when the launch summarized the prompt, so the
    spoken feature matches the terminal title without a second OpenRouter call.
    """
    tracker = load_tracker_module()
    forwarded = {}

    monkeypatch.setattr(
        tracker, "read_project_feature_label", lambda project_path: "Fix window drag crash"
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

    monkeypatch.setattr(tracker, "read_project_feature_label", lambda project_path: "Some cached feature")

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


def test_launch_agent_passes_project_metadata_for_qa_ca_and_ka(monkeypatch):
    """Local, Codex, and Kilo launch environments should all include project metadata."""
    tracker = load_tracker_module()
    launches = []
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example_project")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Example Project")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launches.append((kind, env)),
    )

    tracker.launch_agent("codex", "prompt")
    tracker.launch_agent("kilo", "prompt")
    env = tracker.agent_metadata_env("qwen", "/repo/example_project", "Example Project", 1)
    launches.append(("qwen", env))

    assert {kind for kind, _env in launches} == {"codex", "kilo", "qwen"}
    for _kind, launch_env in launches:
        assert launch_env["CODEX_AGENT_PROJECT_PATH"] == "/repo/example_project"
        assert launch_env["CODEX_AGENT_PROJECT_NAME"] == "Example Project"


def test_launch_agent_places_reasoning_override_before_resume(monkeypatch):
    """Codex reasoning overrides should be global options, not prompt text."""
    tracker = load_tracker_module()
    launched = {}
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("codex", "continue", resume=True, reasoning_effort="xhigh")

    assert launched["command"] == [
        tracker.AGENT_TYPES["codex"]["command"],
        "-c",
        'model_reasoning_effort="xhigh"',
        "resume",
        "continue",
    ]


def test_terminal_prompt_title_compacts_and_truncates_tty_output(monkeypatch):
    """Prompt titles should be readable and bounded for Kitty tabs."""
    tracker = load_tracker_module()

    class FakeTty:
        def __init__(self):
            """Initialize the helper instance."""
            self.value = ""
            self.flushed = False

        def isatty(self):
            """Report whether the test stream is attached to a terminal."""
            return True

        def write(self, value):
            """Capture text written to the test stream."""
            self.value += value

        def flush(self):
            """Flush the test stream."""
            self.flushed = True

    output = FakeTty()
    monkeypatch.setattr(tracker.sys, "stdout", output)
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.delenv("KITTY_WINDOW_ID", raising=False)

    tracker.set_terminal_prompt_title("  fix\n   the tests " + ("x" * 100), max_length=24)

    assert output.value == "\033]2;fix the tests xxxxxxx...\007"
    assert output.flushed is True


def test_terminal_prompt_title_skips_non_tty(monkeypatch):
    """Redirected command output must not contain terminal control sequences."""
    tracker = load_tracker_module()
    output = io.StringIO()
    monkeypatch.setattr(tracker.sys, "stdout", output)
    monkeypatch.delenv("KITTY_WINDOW_ID", raising=False)

    tracker.set_terminal_prompt_title("fix tests")

    assert output.getvalue() == ""


def test_terminal_prompt_title_locks_kitty_window(monkeypatch):
    """Kitty titles should be permanent so Codex cannot replace them."""
    tracker = load_tracker_module()
    calls = []

    class FakeTty(io.StringIO):
        def isatty(self):
            """Report whether the test stream is attached to a terminal."""
            return True

    monkeypatch.setattr(tracker.sys, "stdout", FakeTty())
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setenv("KITTY_WINDOW_ID", "42")
    monkeypatch.setattr(tracker.shutil, "which", lambda command: "/usr/bin/kitty")
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: calls.append((command, kwargs))
        or type("Result", (), {"returncode": 0})(),
    )

    tracker.set_terminal_prompt_title("fix qa and ca")

    assert calls[0][0] == [
        "kitty",
        "@",
        "set-tab-title",
        "--match",
        "window_id:42",
        "fix qa and ca",
    ]
    assert calls[1][0] == [
        "kitty",
        "@",
        "set-window-title",
        "--match",
        "id:42",
        "fix qa and ca",
    ]
    assert tracker.sys.stdout.getvalue() == ""


def test_prompt_title_with_git_context_includes_project_and_commit(monkeypatch):
    """Commit-mode titles should keep the project name and Git summary visible."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker_project_context, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(
        tracker_project_context,
        "git_summary_for_project",
        lambda project_path="": "main abc1234",
    )

    assert tracker.prompt_title_with_git_context("fix tests", "/repo/example") == (
        "fix tests · Project X · main abc1234"
    )


def test_terminal_prompt_title_targets_kitty_without_tty(monkeypatch):
    """The background watcher should update a captured Kitty window."""
    tracker = load_tracker_module()
    calls = []
    monkeypatch.setattr(tracker.sys, "stdout", io.StringIO())
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setattr(tracker.shutil, "which", lambda command: "/usr/bin/kitty")
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: calls.append(command)
        or type("Result", (), {"returncode": 0})(),
    )

    tracker.set_terminal_prompt_title("follow up prompt", kitty_window_id="73")

    assert calls == [
        ["kitty", "@", "set-tab-title", "--match", "window_id:73", "follow up prompt"],
        ["kitty", "@", "set-window-title", "--match", "id:73", "follow up prompt"],
    ]


def test_terminal_prompt_title_writes_captured_terminal_device(monkeypatch, tmp_path):
    """The watcher should fall back to the launch terminal when Kitty RPC is unavailable."""
    tracker = load_tracker_module()
    terminal = tmp_path / "terminal"
    terminal.write_text("", encoding="utf-8")
    monkeypatch.setattr(tracker.sys, "stdout", io.StringIO())
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setattr(tracker.shutil, "which", lambda command: None)

    tracker.set_terminal_prompt_title(
        "follow up prompt",
        kitty_window_id="73",
        terminal_device=str(terminal),
    )

    assert terminal.read_text(encoding="utf-8") == "\033]2;follow up prompt\007"


def test_codex_followup_user_message_updates_captured_kitty_title(monkeypatch, tmp_path):
    """Native Codex follow-ups should retitle the original Kitty window once."""
    tracker = load_tracker_module()
    titled = []
    path = tmp_path / "rollout.jsonl"
    state = tracker.default_state()
    state["agents"]["codex-run"] = {
        "token": "codex-run",
        "kind": "codex",
        "cwd": "/project",
        "kitty_window_id": "91",
        "started_at": tracker.now(),
    }
    state.setdefault("session_context", {})[str(path)] = {"cwd": "/project"}
    monkeypatch.setattr(
        tracker,
        "set_terminal_prompt_title",
        lambda prompt, **kwargs: titled.append((prompt, kwargs)),
    )
    line = json.dumps(
        {
            "timestamp": "2026-06-10T12:00:00Z",
            "type": "event_msg",
            "payload": {"type": "user_message", "message": "fix the follow up"},
        }
    )

    tracker.process_session_line(state, path, line)
    tracker.process_session_line(state, path, line)

    # Retitling always appends the project context (" · Project") after the
    # raw follow-up text.
    assert titled == [
        (
            "fix the follow up · Project",
            {"kitty_window_id": "91", "terminal_device": ""},
        )
    ]
    assert state["agents"]["codex-run"]["task_description"] == "fix the follow up"


def test_codex_session_complete_uses_stored_task_description(monkeypatch, tmp_path):
    """Native Codex session completions should announce the stored task."""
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

    def fake_announce_finish_once(*args, **kwargs):
        """Capture completion announcements."""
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

    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T11:59:59Z", "type": "turn_context", "payload": {"cwd": "/home/mk/projects/agent_command_center", "turn_id": "turn-1"}}))
    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T12:00:00Z", "type": "event_msg", "payload": {"type": "user_message", "message": "fix the tests"}}))
    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T12:00:01Z", "type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn-1"}}))
    tracker.process_session_line(state, path, json.dumps({"timestamp": "2026-06-10T12:00:02Z", "type": "event_msg", "payload": {"type": "task_complete", "turn_id": "turn-1"}}))

    assert captured["label"] == "codex"
    assert captured["project_name"] == "Agent Command Center"
    assert captured["current_project_path"] == "/home/mk/projects/agent_command_center"
    assert captured["task_description"] == "fix the tests"
    expected = tracker.agent_announcement_text(
        captured["label"],
        captured["project_name"],
        "finish",
        captured["current_project_path"],
        captured["task_description"],
    )
    assert expected == "codex finished on agent_command_center"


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

    @contextmanager
    def fake_locked_state():
        """Provide the tracker state used by cmd_turn_complete."""
        yield state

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

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "announce_finish_once", fake_announce_finish_once)

    args = type("Args", (), {"queue_id": "", "token": "codex-run", "status": 0})()
    assert tracker.cmd_turn_complete(args) == 0

    assert state["agents"]["codex-run"]["active_turn"] is False
    assert captured == {
        "key": "codex-run",
        "label": "codex",
        "task_description": "fix tts",
        "model_name": "GPT-5.5",
    }


def test_ca_passes_reasoning_separately_from_prompt(monkeypatch):
    """The ca reasoning selection should not be included in the AI prompt."""
    tracker = load_tracker_module()
    launched = {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False, reasoning_effort=None: launched.update(
            {
                "kind": kind,
                "prompt": prompt,
                "resume": resume,
                "reasoning_effort": reasoning_effort,
            }
        )
        or 127,
    )

    args = type("Args", (), {"prompt": ["hello"], "reasoning_effort": "medium"})()
    result = tracker.cmd_launch_codex(args)

    assert result == 127
    assert launched == {
        "kind": "codex",
        "prompt": "hello",
        "resume": False,
        "reasoning_effort": "medium",
    }


def test_ca_sets_terminal_title_from_prompt_summary(monkeypatch):
    """Codex launches title the terminal with the summarized feature label.

    The label is summarized from the raw prompt (not the enriched text) and
    cached for the project so the finish announcement speaks the same feature;
    the title still carries the project context appended after " · ".
    """
    tracker = load_tracker_module()
    titled = []
    stored = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", titled.append)
    monkeypatch.setattr(
        tracker,
        "summarize_prompt",
        lambda *a, **k: type("R", (), {"status": tracker.STATUS_OK, "label": "Fix tests", "detail": ""})(),
    )
    monkeypatch.setattr(
        tracker, "store_project_feature_label", lambda project_path, label: stored.append((project_path, label))
    )
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched: {prompt}")
    monkeypatch.setattr(tracker, "launch_agent", lambda *args, **kwargs: 127)

    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "fix", "tests"]))

    assert result == 127
    assert titled == ["Fix tests · Repo"]
    assert stored == [("/repo", "Fix tests")]


def test_qa_sets_terminal_title_from_prompt_summary(monkeypatch):
    """Local launches title the terminal with the summarized feature label."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", "0")
    tracker = load_tracker_module()
    titled = []
    queued = []
    stored = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", titled.append)
    monkeypatch.setattr(
        tracker,
        "summarize_prompt",
        lambda *a, **k: type("R", (), {"status": tracker.STATUS_OK, "label": "Fix tests", "detail": ""})(),
    )
    monkeypatch.setattr(
        tracker, "store_project_feature_label", lambda project_path, label: stored.append((project_path, label))
    )
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched: {prompt}")
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False: queued.append(prompt) or 127,
    )

    result = tracker.cmd_queue_qwen(
        type("Args", (), {"prompt": ["fix", "tests"], "goal": False, "supergoal_repo": ""})()
    )

    assert result == 127
    assert titled == ["Fix tests · Repo"]
    assert stored == [("/repo", "Fix tests")]
    assert queued == ["enriched: fix tests"]


def test_qa_goal_preserves_goal_prefix_for_local_activation(monkeypatch):
    """Local goal shortcuts should reach activation with /goal at the prompt start."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", "0")
    tracker = load_tracker_module()
    queued = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda prompt: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False: queued.append(prompt) or 127,
    )

    result = tracker.cmd_queue_qwen(tracker.parse_args(["qa", "-g", "fix", "tests"]))

    assert result == 127
    assert queued == ["/goal fix tests"]


def test_qa_literal_goal_prompt_is_preserved(monkeypatch):
    """A literal qa /goal prompt should not be stripped or rewritten."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", "0")
    tracker = load_tracker_module()
    queued = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda prompt: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False: queued.append(prompt) or 127,
    )

    result = tracker.cmd_queue_qwen(tracker.parse_args(["qa", "/goal", "fix", "tests"]))

    assert result == 127
    assert queued == ["/goal fix tests"]


def test_tracker_parser_accepts_goal_and_supergoal_shortcuts():
    """Command-line flags should be recognized before the REMAINDER prompt."""
    tracker = load_tracker_module()

    args = tracker.parse_args(["ca", "-l", "fix", "tests"])
    assert args.reasoning_effort == "low"
    assert args.prompt == ["fix", "tests"]
    assert args.goal is False
    assert args.supergoal_repo == ""

    args = tracker.parse_args([
        "cr",
        "-g",
        "--supergoal",
        "mikaeltorni/agent_command_center",
        "follow up",
    ])
    assert args.reasoning_effort == "low"
    assert args.goal is True
    assert args.supergoal_repo == "mikaeltorni/agent_command_center"
    assert args.prompt == ["follow up"]


    args = tracker.parse_args(["ca", "-sg", "start", "editing"])
    assert args.reasoning_effort == "low"
    assert args.goal is False
    repo_arg, supergoal_requested = tracker._supergoal_args(args)
    assert repo_arg == ""
    assert supergoal_requested is True
    assert args.prompt == ["start", "editing"]

    args = tracker.parse_args(["cca", "-r", "-g", "-h", "keep", "working"])
    assert args.recursive is True
    assert args.goal is True
    assert args.reasoning_effort == "high"
    assert args.prompt == ["keep", "working"]

    args = tracker.parse_args(["ccr", "-xh"])
    assert args.reasoning_effort == "xhigh"
    assert args.prompt == []


def test_commit_alias_parser_accepts_flags():
    """Commit aliases should keep their special shortcuts and commit mode on."""
    tracker = load_tracker_module()

    args = tracker.parse_args(["cac", "-g", "fix", "tests"])
    assert args.commit_mode is True
    assert args.goal is True
    assert args.reasoning_effort == "low"
    assert args.prompt == ["fix", "tests"]

    args = tracker.parse_args(["kac", "-g", "start", "editing"])
    assert args.commit_mode is True
    assert args.reasoning_effort == "low"
    assert args.prompt == ["start", "editing"]

    args = tracker.parse_args(["qac", "-g", "fix", "local"])
    assert args.commit_mode is True
    assert args.goal is True
    assert args.reasoning_effort == "low"
    assert args.prompt == ["fix", "local"]

    args = tracker.parse_args(["ccc", "-r", "-g", "keep", "working"])
    assert args.commit_mode is True
    assert args.recursive is True
    assert args.goal is True
    assert args.reasoning_effort == "low"
    assert args.prompt == ["keep", "working"]


def test_commit_alias_launches_apply_skill_and_project_titles(monkeypatch):
    """Commit aliases should prefix prompts, use project/git titles, and carry completion messages."""
    tracker = load_tracker_module()
    launched = []
    titled = []
    queued = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker_project_context, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(
        tracker_project_context,
        "git_summary_for_project",
        lambda project_path="": "main abc1234",
    )
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", titled.append)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched:{prompt}")

    def fake_launch_agent(kind, prompt, resume=False, reasoning_effort=None, **kwargs):
        """Capture launch kwargs without actually launching."""
        launched.append((kind, prompt, resume, reasoning_effort, kwargs))
        return 127

    monkeypatch.setattr(tracker, "launch_agent", fake_launch_agent)

    def fake_queue_qwen_turn(
        prompt,
        resume=False,
        session_id="",
        resume_all=False,
        completion_message="",
        **kwargs,
    ):
        """Capture queued Qwen kwargs without actually queuing."""
        queued.append((prompt, resume, completion_message))
        return 127

    monkeypatch.setattr(tracker, "queue_qwen_turn", fake_queue_qwen_turn)

    for alias, kind in (("cac", "codex"), ("kac", "kilo"), ("ccc", "claude")):
        args = tracker.parse_args([alias, "fix", "tests"])
        assert args.commit_mode is True
        result = getattr(tracker, f"cmd_launch_{kind}")(args)
        assert result == 127

    args = tracker.parse_args(["qac", "fix", "tests"])
    result = tracker.cmd_queue_qwen(args)
    assert result == 127

    expected_title = "fix tests · Project X · main abc1234"
    expected_prompt = "enriched:/skill commit\nfix tests"
    claude_prompt = (
        f"enriched:{tracker.CLAUDE_COMMIT_INSTRUCTION}\n\nAdditional context: fix tests"
    )
    completion_message = "Project X commit complete"
    assert titled == [expected_title] * 4

    for kind, prompt, resume, reasoning_effort, kwargs in launched:
        assert kind in {"codex", "claude", "kilo"}
        assert prompt == (claude_prompt if kind == "claude" else expected_prompt)
        assert resume is False
        assert reasoning_effort == "low"
        assert kwargs["completion_message"] == completion_message

    queued_prompt, queued_resume, queued_completion = queued[0]
    assert queued_prompt == expected_prompt
    assert queued_resume is False
    assert queued_completion == completion_message


def test_prompt_from_args_allow_empty_does_not_read_stdin(monkeypatch):
    """allow_empty must short-circuit before stdin so bare `cac` never blocks."""
    tracker = load_tracker_module()

    def boom():
        """Fail loudly if stdin.read() is invoked despite allow_empty=True."""
        raise AssertionError("stdin.read() must not be called when allow_empty=True")

    monkeypatch.setattr(tracker.sys.stdin, "read", boom)
    assert tracker.prompt_from_args_or_stdin([], allow_empty=True) == ""


def test_bare_commit_alias_runs_commit_skill_without_prompt(monkeypatch):
    """`cac`/`ccc`/`kac` with no prompt should auto-run the commit skill on the cwd repo."""
    tracker = load_tracker_module()
    launched = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker, "git_summary_for_project", lambda project_path="": "main abc1234")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)

    def fake_launch_agent(kind, prompt, resume=False, reasoning_effort=None, **kwargs):
        """Record the launch invocation and return a sentinel exit code."""
        launched.append((kind, prompt, kwargs))
        return 127

    monkeypatch.setattr(tracker, "launch_agent", fake_launch_agent)

    for alias, kind in (("cac", "codex"), ("kac", "kilo"), ("ccc", "claude")):
        args = tracker.parse_args([alias])
        assert args.commit_mode is True
        result = getattr(tracker, f"cmd_launch_{kind}")(args)
        assert result == 127

    assert len(launched) == 3
    for kind, prompt, kwargs in launched:
        if kind == "claude":
            assert prompt == tracker.CLAUDE_COMMIT_INSTRUCTION
        else:
            assert prompt == "/skill commit"
        assert kwargs["completion_message"] == "Project X commit complete"


def test_claude_launch_uses_native_effort_and_resume_flags(monkeypatch):
    """Claude launches should use its CLI flags instead of Codex config flags."""
    tracker = load_tracker_module()
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide an empty tracker state for the Claude launch."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "exec_agent_command", lambda kind, path, env, command: commands.append(command))
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

    tracker.launch_agent("claude", "continue work", resume=True, reasoning_effort="high")

    assert commands == [[
        str(Path.home() / ".local/bin/claude"),
        "--dangerously-skip-permissions",
        "--effort",
        "high",
        "--continue",
        "continue work",
    ]]

    args = tracker.parse_args(["qa", "-g", "fix", "local"])
    assert args.goal is True
    assert args.supergoal_repo == ""
    assert args.prompt == ["fix", "local"]

    args = tracker.parse_args(["qa", "-sg", "start", "editing"])
    repo_arg, supergoal_requested = tracker._supergoal_args(args)
    assert repo_arg == ""
    assert supergoal_requested is True
    assert args.prompt == ["start", "editing"]

    args = tracker.parse_args(["ka", "-g", "fix", "with", "kilo"])
    assert args.goal is True
    assert args.supergoal_repo == ""
    assert args.prompt == ["fix", "with", "kilo"]

    args = tracker.parse_args(["ka", "-sg", "start", "editing"])
    repo_arg, supergoal_requested = tracker._supergoal_args(args)
    assert repo_arg == ""
    assert supergoal_requested is True
    assert args.prompt == ["start", "editing"]


def test_claude_metadata_env_enables_demo_privacy_mode():
    """Claude launches should hide account details in the startup UI."""
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("claude", "/repo", "Repo", 1)

    assert env["IS_DEMO"] == "1"


def test_ca_goal_supergoal_prefixes_and_researches(monkeypatch):
    """The ca goal shortcut should launch /goal with web research included."""
    tracker = load_tracker_module()
    launched = {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "fetch_supergoal_research",
        lambda repo="": f"research for {repo}",
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False, reasoning_effort=None: launched.update(
            {
                "kind": kind,
                "prompt": prompt,
                "resume": resume,
                "reasoning_effort": reasoning_effort,
            }
        )
        or 127,
    )

    args = type("Args", (), {
        "prompt": ["improve"],
        "reasoning_effort": "low",
        "goal": True,
        "supergoal_repo": "mikaeltorni/agent_command_center",
    })()
    result = tracker.cmd_launch_codex(args)

    assert result == 127
    assert launched == {
        "kind": "codex",
        "prompt": (
            "/goal improve\n"
            "\nSearch results for `mikaeltorni/agent_command_center`:\n"
            "research for mikaeltorni/agent_command_center\n"
        ),
        "resume": False,
        "reasoning_effort": "low",
    }


def test_ca_supergoal_also_uses_goal_prefix(monkeypatch):
    """A prompted -sg supergoal request should run the repo question prefix too."""
    tracker = load_tracker_module()
    launched = {}
    fetch_calls = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "fetch_supergoal_research",
        lambda repo="": fetch_calls.append(repo) or f"research for {repo}",
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False, reasoning_effort=None: launched.update(
            {"kind": kind, "prompt": prompt, "resume": resume, "reasoning_effort": reasoning_effort}
        )
        or 127,
    )

    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "-sg", "start", "editing"]))

    assert result == 127
    assert fetch_calls == [""]
    assert launched["prompt"].startswith("/goal start editing\n")
    assert "\nSearch results for `the default repository`:\nresearch for \n" in launched["prompt"]
    assert launched["reasoning_effort"] == "low"


def test_sg_search_prints_supergoal_results(monkeypatch):
    """The sg subcommand should print internet research without launching a session."""
    tracker = load_tracker_module()
    captured = io.StringIO()

    monkeypatch.setattr(
        tracker,
        "fetch_supergoal_research",
        lambda repo="": f"research for {repo}",
    )

    with redirect_stdout(captured):
        result = tracker.cmd_supergoal_search(type("Args", (), {"repo": "mikaeltorni/agent_command_center"})())

    assert result == 0
    assert captured.getvalue() == "research for mikaeltorni/agent_command_center\n"


def test_duckduckgo_supergoal_parser_unescapes_html(monkeypatch):
    """The supergoal web parser should handle escaped search-result HTML."""
    tracker = load_tracker_module()

    class FakeResponse:
        def __enter__(self):
            """Enter the test context manager."""
            return self

        def __exit__(self, exc_type, exc, tb):
            """Exit the test context manager."""
            return False

        def read(self):
            """Read the configured test input."""
            return b"<a rel=\"nofollow\">Repository purpose &amp; mission</a>"

    monkeypatch.setattr(
        tracker.request,
        "urlopen",
        lambda url, headers=None, timeout=8.0: FakeResponse(),
    )

    results = tracker._duckduckgo_supergoal_results("example/repo")

    assert any(result == "Search result: Repository purpose & mission" for result in results)


def test_ka_prompt_launches_kilo_run_auto(monkeypatch):
    """Prompted ka launches should enrich prompts and run Kilo autonomously."""
    tracker = load_tracker_module()
    launched = {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched: {prompt}")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False: launched.update({"kind": kind, "prompt": prompt, "resume": resume}) or 127,
    )

    result = tracker.cmd_launch_kilo(
        type("Args", (), {"prompt": ["fix", "tests"], "goal": False, "supergoal_repo": ""})()
    )

    assert result == 127
    assert launched == {"kind": "kilo", "prompt": "enriched: fix tests", "resume": False}
    assert tracker.AGENT_TYPES["kilo"]["args"] == ["run", "--auto"]


def test_ka_goal_prefix_reaches_kilo(monkeypatch):
    """Kilo goal shortcuts should pass the shared /goal convention to the CLI."""
    tracker = load_tracker_module()
    launched = {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False: launched.update(
            {"kind": kind, "prompt": prompt, "resume": resume}
        )
        or 127,
    )

    result = tracker.cmd_launch_kilo(tracker.parse_args(["ka", "-g", "complete", "requested", "work"]))

    assert result == 127
    assert launched == {"kind": "kilo", "prompt": "/goal complete requested work", "resume": False}


def test_followup_chain_allows_qwen_interrupt_without_queue_id(monkeypatch):
    """Chained Local follow-ups should be interruptible after the original queue item is done."""
    tracker = load_tracker_module()
    interrupted = []

    monkeypatch.setattr(tracker, "pid_alive", lambda pid: True)
    monkeypatch.setattr(tracker.os, "getpgid", lambda pid: 4242)
    monkeypatch.setattr(tracker.os, "getpgrp", lambda: 100)
    monkeypatch.setattr(tracker.os, "killpg", lambda pgid, signal: interrupted.append((pgid, signal)))
    monkeypatch.setattr(tracker, "append_log", lambda message: None)

    tracker.interrupt_qwen_wrapper_after_turn(
        {
            "kind": "qwen",
            "queue_id": "",
            "followup_chain": True,
            "pid": 1234,
            "child_pid": 0,
        },
        "session-task-complete",
    )

    assert interrupted == [(4242, tracker.signal.SIGINT)]


def test_finished_queue_id_does_not_clear_followup_chain():
    """Tracker session updates may clear stale queue ids but must preserve follow-up chaining."""
    tracker = load_tracker_module()
    state = {
        "agents": {
            "token": {
                "token": "token",
                "queue_id": "qa-done",
                "followup_chain": True,
                "active_turn": False,
                "active_turn_id": "",
            }
        },
        "qwen_queue": [{"id": "qa-done", "status": "done"}],
        "session_agent_tokens": {},
    }
    agent = state["agents"]["token"]

    changed = tracker.mark_agent_turn_started(
        state,
        agent,
        Path("/tmp/session.jsonl"),
        {"turn_id": "turn-2", "last_completed_turn_id": ""},
    )

    assert changed is True
    assert agent["queue_id"] == ""
    assert agent["followup_chain"] is True


def test_qr_without_prompt_launches_resume_all_picker(monkeypatch):
    """No-argument qr should launch Qwen's resume picker and preserve follow-up chaining."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 2)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "env": env, "command": command}
        ),
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert launched["kind"] == "qwen"
    assert launched["command"] == [tracker.AGENT_TYPES["qwen"]["command"], "resume", "--all"]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_prompt_direct_launch_marks_followup_chain(monkeypatch):
    """Prompted direct qr resumes should also show the next qwen follow-up prompt."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", "0")
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 2)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: f"enriched: {prompt}")
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"env": env, "command": command}),
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": ["continue"], "session_id": ""})())

    assert result == 127
    assert launched["command"] == [tracker.AGENT_TYPES["qwen"]["command"], "resume", "enriched: continue"]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_without_prompt_queues_resume_all_picker_when_slot_busy(monkeypatch):
    """No-argument qr should keep the picker request when waiting for a Local slot."""
    tracker = load_tracker_module()
    state = {"agents": {"busy": {"kind": "qwen", "active_turn": True}}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    queued = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield state

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 1)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False, session_id="", resume_all=False: queued.update(
            {"prompt": prompt, "resume": resume, "session_id": session_id, "resume_all": resume_all}
        ) or 127,
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert queued == {"prompt": "", "resume": True, "session_id": "", "resume_all": True}


def test_announcement_text_prefixes_model_name():
    """Launcher-tracked announcements should lead with the full model name."""
    tracker = load_tracker_module()

    assert tracker.agent_announcement_text(
        "claude", "Example Project", "start", model_name="Claude Fable 5"
    ) == "Claude Fable 5. Project Example Project started"
    assert tracker.agent_announcement_text(
        "codex",
        "Agent Command Center",
        "finish",
        "/home/mk/projects/agent_command_center",
        model_name="GPT-5.5",
    ) == "GPT-5.5. codex finished on agent_command_center"
    assert tracker.agent_announcement_text(
        "codex",
        "Example Project",
        "finish",
        completion_message="Example Project commit complete",
        model_name="GPT-5.5",
    ) == "GPT-5.5. Example Project commit complete"
    # Sessions launched outside the helpers carry no model name and keep the
    # original wording.
    assert tracker.agent_announcement_text("codex", "", "finish") == "codex ended"


def test_default_model_for_kind_reads_runtime_configs(monkeypatch, tmp_path):
    """Default models should come from each runtime's own config files."""
    tracker = load_tracker_module()

    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "config.toml").write_text('model = "gpt-5.5"\n', encoding="utf-8")
    claude_home = tmp_path / "claude"
    claude_home.mkdir()
    (claude_home / "settings.json").write_text(json.dumps({"model": "haiku"}), encoding="utf-8")
    monkeypatch.setitem(tracker.AGENT_TYPES["codex"], "codex_home", str(codex_home))
    monkeypatch.setitem(tracker.AGENT_TYPES["claude"], "codex_home", str(claude_home))
    monkeypatch.setenv("QWEN_CODEX_LMSTUDIO_MODEL", "qwen3-coder-30b")

    assert tracker.default_model_for_kind("codex") == "gpt-5.5"
    assert tracker.default_model_for_kind("claude") == "haiku"
    assert tracker.default_model_for_kind("qwen") == "qwen3-coder-30b"


def test_agent_metadata_env_includes_spoken_model_name(monkeypatch, tmp_path):
    """Launcher env metadata should carry the spoken default model name."""
    tracker = load_tracker_module()
    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "config.toml").write_text('model = "gpt-5.5"\n', encoding="utf-8")
    monkeypatch.setitem(tracker.AGENT_TYPES["codex"], "codex_home", str(codex_home))

    env = tracker.agent_metadata_env("codex", "/repo", "Example Project", 1)

    assert env["CODEX_AGENT_MODEL_NAME"] == "GPT 5 point 5"


# --- Workspace announcement -------------------------------------------------


def test_xprop_desktop_index_parses_cardinal(monkeypatch):
    """The xprop parser should extract the 0-based desktop index."""
    tracker = load_tracker_module()
    monkeypatch.setattr(
        tracker, "_capture_command", lambda cmd, timeout=1.0: "_NET_WM_DESKTOP(CARDINAL) = 3"
    )
    assert tracker._xprop_desktop_index(["-id", "0x1", "_NET_WM_DESKTOP"]) == 3


def test_xprop_desktop_index_rejects_sticky_and_garbage(monkeypatch):
    """Sticky windows (0xFFFFFFFF -> -1) and unparseable output yield None."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "_capture_command", lambda cmd, timeout=1.0: "_NET_WM_DESKTOP(CARDINAL) = -1")
    assert tracker._xprop_desktop_index(["-root", "_NET_WM_DESKTOP"]) is None
    monkeypatch.setattr(tracker, "_capture_command", lambda cmd, timeout=1.0: "no property")
    assert tracker._xprop_desktop_index(["-root", "_NET_WM_DESKTOP"]) is None


def test_detect_terminal_workspace_prefers_windowid(monkeypatch):
    """On X11, the CLI's own terminal window decides the spoken workspace."""
    tracker = load_tracker_module()
    monkeypatch.setenv("WINDOWID", "0xabc")

    def fake_capture(cmd, timeout=1.0):
        """Return desktop output only for the CLI's own window query."""
        if cmd[:1] == ["xprop"] and "_NET_WM_DESKTOP" in cmd and "0xabc" in cmd:
            return "_NET_WM_DESKTOP(CARDINAL) = 3"
        return ""  # sway/hyprland unavailable

    monkeypatch.setattr(tracker, "_capture_command", fake_capture)
    # 0-based index 3 -> human-friendly workspace 4.
    assert tracker.detect_terminal_workspace() == "4"


def test_detect_terminal_workspace_falls_back_to_current_desktop(monkeypatch):
    """Without a window id, the visible workspace is the best available guess."""
    tracker = load_tracker_module()
    monkeypatch.delenv("WINDOWID", raising=False)

    def fake_capture(cmd, timeout=1.0):
        """Report a 0x0 active window so detection falls back to current desktop."""
        if cmd == ["xprop", "-root", "_NET_ACTIVE_WINDOW"]:
            return "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0"
        if cmd == ["xprop", "-root", "_NET_CURRENT_DESKTOP"]:
            return "_NET_CURRENT_DESKTOP(CARDINAL) = 1"
        return ""

    monkeypatch.setattr(tracker, "_capture_command", fake_capture)
    assert tracker.detect_terminal_workspace() == "2"


def test_detect_terminal_workspace_supports_sway(monkeypatch):
    """sway's focused workspace name is used for non-X11 terminals."""
    tracker = load_tracker_module()
    monkeypatch.delenv("WINDOWID", raising=False)

    def fake_capture(cmd, timeout=1.0):
        """Return a sway workspace list with one focused entry."""
        if cmd == ["swaymsg", "-t", "get_workspaces"]:
            return json.dumps([{"name": "1", "focused": False}, {"name": "code", "focused": True}])
        return ""

    monkeypatch.setattr(tracker, "_capture_command", fake_capture)
    assert tracker.detect_terminal_workspace() == "code"


def test_detect_terminal_workspace_empty_when_undetectable(monkeypatch):
    """No detector succeeding yields an empty label (suffix is then skipped)."""
    tracker = load_tracker_module()
    monkeypatch.delenv("WINDOWID", raising=False)
    monkeypatch.setattr(tracker, "_capture_command", lambda cmd, timeout=1.0: "")
    assert tracker.detect_terminal_workspace() == ""


def test_with_workspace_suffix_appends_detected_workspace(monkeypatch):
    """Every spoken message should end by stating the workspace."""
    tracker = load_tracker_module()
    monkeypatch.delenv("AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE", raising=False)
    monkeypatch.setattr(tracker, "detect_terminal_workspace", lambda: "4")

    assert tracker.with_workspace_suffix("Project X started") == "Project X started on workspace 4"
    # Trailing punctuation is normalized before the suffix is added.
    assert tracker.with_workspace_suffix("codex ended.") == "codex ended on workspace 4"


def test_with_workspace_suffix_is_idempotent(monkeypatch):
    """Re-applying the suffix must not stack duplicate workspace phrases."""
    tracker = load_tracker_module()
    monkeypatch.delenv("AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE", raising=False)
    monkeypatch.setattr(tracker, "detect_terminal_workspace", lambda: "4")

    once = tracker.with_workspace_suffix("Project X started")
    assert tracker.with_workspace_suffix(once) == once


def test_with_workspace_suffix_noop_when_undetectable(monkeypatch):
    """Messages are unchanged when the workspace cannot be determined."""
    tracker = load_tracker_module()
    monkeypatch.delenv("AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE", raising=False)
    monkeypatch.setattr(tracker, "detect_terminal_workspace", lambda: "")
    assert tracker.with_workspace_suffix("Project X started") == "Project X started"


def test_with_workspace_suffix_respects_disable_env(monkeypatch):
    """Setting the opt-out env var leaves the message untouched."""
    tracker = load_tracker_module()
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE", "0")
    monkeypatch.setattr(tracker, "detect_terminal_workspace", lambda: "4")
    assert tracker.with_workspace_suffix("Project X started") == "Project X started"


def test_cmd_voice_speaks_with_workspace_suffix(monkeypatch):
    """cmd_voice (daemon + direct path) routes text through the suffix."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "with_workspace_suffix", lambda text: f"{text} on workspace 4")
    spoken = {}

    def fake_speak(text, voice, codex_home, play=True):
        """Capture the text handed to the synthesizer without speaking."""
        spoken["text"] = text
        return True

    monkeypatch.setattr(tracker, "speak_with_kokoro", fake_speak)
    args = argparse.Namespace(text="codex ended", voice="af_sky", codex_home="/tmp", no_play=False)
    assert tracker.cmd_voice(args) == 0
    assert spoken["text"] == "codex ended on workspace 4"


def test_cmd_test_tts_overlay_uses_reserved_voice_and_bypasses_no_audio(monkeypatch):
    """The explicit test overlay should speak the OpenRouter marker audibly."""
    tracker = load_tracker_module()
    spoken = []
    fallbacks = []
    monkeypatch.setenv("CODEX_AGENT_TRACKER_NO_AUDIO", "1")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE", "1")

    def fake_speak(text, voice, codex_home, play=True, ignore_silent=False):
        """Capture the overlay call and assert no-audio was cleared for it."""
        spoken.append((text, voice, str(codex_home), play, ignore_silent))
        assert "CODEX_AGENT_TRACKER_NO_AUDIO" not in tracker.os.environ
        assert tracker.os.environ["AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE"] == "0"
        return True

    monkeypatch.setattr(tracker, "speak_with_kokoro", fake_speak)
    monkeypatch.setattr(tracker, "fallback_speak", lambda text, ignore_silent=False: fallbacks.append(text))

    args = argparse.Namespace(text=tracker.TEST_TTS_MESSAGE, voice=tracker.TEST_TTS_VOICE, codex_home="/tmp")
    assert tracker.cmd_test_tts_overlay(args) == 0
    assert spoken == [("OPENROUTER API SUMMARY testing", "af_nova", "/tmp", True, True)]
    assert fallbacks == []
    assert tracker.os.environ["CODEX_AGENT_TRACKER_NO_AUDIO"] == "1"
    assert tracker.os.environ["AGENT_COMMAND_CENTER_ANNOUNCE_WORKSPACE"] == "1"


def test_cmd_test_tts_overlay_respects_opt_out(monkeypatch):
    """The test overlay can be disabled for environments without audio."""
    tracker = load_tracker_module()
    spoken = []
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TEST_TTS", "0")
    monkeypatch.setattr(tracker, "speak_with_kokoro", lambda *args, **kwargs: spoken.append(args) or True)

    args = argparse.Namespace(text=tracker.TEST_TTS_MESSAGE, voice=tracker.TEST_TTS_VOICE, codex_home="/tmp")
    assert tracker.cmd_test_tts_overlay(args) == 0
    assert spoken == []


def test_cmd_announce_speaks_with_workspace_suffix(monkeypatch):
    """cmd_announce (Claude hook path) routes text through the suffix."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "with_workspace_suffix", lambda text: f"{text} on workspace 4")
    spoken = {}

    def fake_speak(text, voice, codex_home, play=True):
        """Capture the text handed to the synthesizer without speaking."""
        spoken["text"] = text
        return True

    monkeypatch.setattr(tracker, "speak_with_kokoro", fake_speak)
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
    assert spoken["text"] == "Project Example Project started on workspace 4"


# ── ACC silent toggle ─────────────────────────────────────────────────────────


def _silent_args(action=None, voice="af_sky", codex_home="/tmp"):
    """Build a Namespace for cmd_silent matching the registered subparser."""
    return argparse.Namespace(action=action, voice=voice, codex_home=codex_home)


def test_acc_silent_env_overrides_flag_file(monkeypatch, tmp_path):
    """ACC_SILENT env wins over the persisted flag and ignores blank values."""
    tracker = load_tracker_module()
    flag = tmp_path / "silent"
    flag.write_text("0\n", encoding="utf-8")
    monkeypatch.setattr(tracker, "SILENT_FLAG_FILE", flag)

    monkeypatch.setenv("ACC_SILENT", "1")
    assert tracker.acc_silent_enabled() is True
    monkeypatch.setenv("ACC_SILENT", "off")
    assert tracker.acc_silent_enabled() is False
    # Blank env falls through to the (currently disabled) flag file.
    monkeypatch.setenv("ACC_SILENT", "  ")
    assert tracker.acc_silent_enabled() is False


def test_acc_silent_reads_flag_file_when_env_unset(monkeypatch, tmp_path):
    """With no env override the persisted flag decides silence."""
    tracker = load_tracker_module()
    flag = tmp_path / "silent"
    monkeypatch.setattr(tracker, "SILENT_FLAG_FILE", flag)
    monkeypatch.delenv("ACC_SILENT", raising=False)

    assert tracker.acc_silent_enabled() is False
    flag.write_text("1\n", encoding="utf-8")
    assert tracker.acc_silent_enabled() is True
    flag.write_text("0\n", encoding="utf-8")
    assert tracker.acc_silent_enabled() is False


def test_play_audio_suppressed_when_silent(monkeypatch):
    """Silent mode suppresses playback (returning success) unless bypassed."""
    tracker = load_tracker_module()
    monkeypatch.delenv("CODEX_AGENT_TRACKER_NO_AUDIO", raising=False)
    monkeypatch.setattr(tracker, "acc_silent_enabled", lambda: True)

    def fail_run(*a, **k):
        """Fail loudly if a player is actually invoked while muted."""
        raise AssertionError("play_audio must not spawn a player while muted")

    monkeypatch.setattr(tracker.subprocess, "run", fail_run)
    # Suppressed playback reports success so callers do not fall back to spd-say.
    assert tracker.play_audio(Path("/tmp/x.wav")) is True

    # ignore_silent bypasses suppression and reaches the player loop.
    played = {}
    monkeypatch.setattr(tracker.shutil, "which", lambda name: f"/usr/bin/{name}")

    def ok_run(cmd, **k):
        """Record the player invocation and report success."""
        played["cmd"] = cmd
        return argparse.Namespace(returncode=0, stderr="")

    monkeypatch.setattr(tracker.subprocess, "run", ok_run)
    assert tracker.play_audio(Path("/tmp/x.wav"), ignore_silent=True) is True
    assert played["cmd"][0].endswith("pw-play")


def test_fallback_speak_suppressed_when_silent(monkeypatch):
    """Silent mode suppresses the desktop fallback synthesizer."""
    tracker = load_tracker_module()
    monkeypatch.delenv("CODEX_AGENT_TRACKER_NO_AUDIO", raising=False)
    monkeypatch.setattr(tracker, "acc_silent_enabled", lambda: True)

    calls = []
    monkeypatch.setattr(tracker.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        tracker.subprocess, "run", lambda *a, **k: calls.append(a) or None
    )

    tracker.fallback_speak("hello")
    assert calls == []
    # ignore_silent lets the toggle confirmation speak.
    tracker.fallback_speak("hello", ignore_silent=True)
    assert len(calls) == 1


def test_cmd_silent_toggle_persists_and_announces(monkeypatch, tmp_path):
    """Toggling flips the persisted flag and speaks the matching confirmation."""
    tracker = load_tracker_module()
    flag = tmp_path / "silent"
    monkeypatch.setattr(tracker, "SILENT_FLAG_FILE", flag)
    monkeypatch.delenv("ACC_SILENT", raising=False)
    monkeypatch.setattr(tracker, "with_workspace_suffix", lambda text, workspace=None: text)

    spoken = []

    def fake_speak(text, voice, codex_home, play=True, ignore_silent=False):
        """Capture toggle announcements and assert they bypass suppression."""
        spoken.append((text, ignore_silent))
        return True

    monkeypatch.setattr(tracker, "speak_with_kokoro", fake_speak)

    # Starts off -> toggle enables it.
    assert tracker.cmd_silent(_silent_args("toggle")) == 0
    assert tracker.acc_silent_enabled() is True
    assert spoken[-1] == (tracker.SILENT_ENABLED_TEXT, True)

    # Toggle again disables it.
    assert tracker.cmd_silent(_silent_args("toggle")) == 0
    assert tracker.acc_silent_enabled() is False
    assert spoken[-1] == (tracker.SILENT_DISABLED_TEXT, True)


def test_cmd_silent_on_off_and_status(monkeypatch, tmp_path, capsys):
    """Explicit on/off set state and status prints it without speaking."""
    tracker = load_tracker_module()
    flag = tmp_path / "silent"
    monkeypatch.setattr(tracker, "SILENT_FLAG_FILE", flag)
    monkeypatch.delenv("ACC_SILENT", raising=False)
    monkeypatch.setattr(tracker, "with_workspace_suffix", lambda text, workspace=None: text)

    spoken = []
    monkeypatch.setattr(
        tracker,
        "speak_with_kokoro",
        lambda *a, **k: spoken.append(a) or True,
    )

    assert tracker.cmd_silent(_silent_args("on")) == 0
    assert flag.read_text(encoding="utf-8").strip() == "1"

    spoken.clear()
    assert tracker.cmd_silent(_silent_args("status")) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "on"
    assert spoken == []  # status never speaks

    assert tracker.cmd_silent(_silent_args("off")) == 0
    assert flag.read_text(encoding="utf-8").strip() == "0"


# ── ACC TTS speed ------------------------------------------------------------


def test_current_tts_speed_defaults_to_installed_env(monkeypatch, tmp_path):
    """The installed default supplies speed until acc speed persists a value."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "TTS_SPEED_FILE", tmp_path / "tts-speed")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TTS_SPEED", "1.5")

    assert tracker.current_tts_speed() == 1.5


def test_current_tts_speed_uses_persisted_when_env_unset(monkeypatch, tmp_path):
    """With no env override, the acc-speed persisted value governs."""
    tracker = load_tracker_module()
    speed_file = tmp_path / "tts-speed"
    speed_file.write_text("1.25\n", encoding="utf-8")
    monkeypatch.setattr(tracker, "TTS_SPEED_FILE", speed_file)
    monkeypatch.delenv("AGENT_COMMAND_CENTER_TTS_SPEED", raising=False)

    assert tracker.current_tts_speed() == 1.25


def test_current_tts_speed_env_overrides_persisted_value(monkeypatch, tmp_path):
    """An explicitly set env var wins over the acc-speed persisted value."""
    tracker = load_tracker_module()
    speed_file = tmp_path / "tts-speed"
    speed_file.write_text("1.25\n", encoding="utf-8")
    monkeypatch.setattr(tracker, "TTS_SPEED_FILE", speed_file)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TTS_SPEED", "2.0")

    assert tracker.current_tts_speed() == 2.0


def test_cmd_speed_sets_status_and_rejects_invalid(monkeypatch, tmp_path, capsys):
    """acc speed reads, writes, and validates the shared TTS speed setting."""
    tracker = load_tracker_module()
    speed_file = tmp_path / "tts-speed"
    monkeypatch.setattr(tracker, "TTS_SPEED_FILE", speed_file)
    monkeypatch.delenv("AGENT_COMMAND_CENTER_TTS_SPEED", raising=False)

    assert tracker.cmd_speed(argparse.Namespace(value=None)) == 0
    assert capsys.readouterr().out.strip() == "1.5"

    assert tracker.cmd_speed(argparse.Namespace(value="1.25")) == 0
    assert speed_file.read_text(encoding="utf-8").strip() == "1.25"
    assert capsys.readouterr().out.strip() == "1.25"

    assert tracker.cmd_speed(argparse.Namespace(value="0")) == 2
    assert speed_file.read_text(encoding="utf-8").strip() == "1.25"


def test_speak_with_kokoro_passes_speed_and_caches_by_speed(monkeypatch, tmp_path):
    """Kokoro generation receives --speed and speed-specific cache filenames."""
    tracker = load_tracker_module()
    codex_home = tmp_path / "codex"
    tts_dir = codex_home / "tts"
    tts_dir.mkdir(parents=True)
    (tts_dir / "kokoro-v1.0.onnx").write_text("", encoding="utf-8")
    (tts_dir / "voices-v1.0.bin").write_text("", encoding="utf-8")
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(tracker, "resolve_uvx", lambda: "/usr/bin/uvx")
    monkeypatch.setattr(tracker, "current_tts_speed", lambda: 1.25)
    monkeypatch.setattr(tracker, "current_tts_volume_percent", lambda: 100)
    monkeypatch.setattr(tracker, "play_audio", lambda path, ignore_silent=False: True)
    calls = []

    def fake_run(cmd, **kwargs):
        """Capture the Kokoro command and create the requested output file."""
        calls.append(cmd)
        Path(cmd[5]).write_text("wav", encoding="utf-8")
        return argparse.Namespace(returncode=0, stderr="")

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)

    assert tracker.speak_with_kokoro("hello", "af_sky", codex_home) is True
    assert calls[0][-2:] == ["--speed", "1.25"]
    audio_files = list((tmp_path / "state" / "voice-cache").glob("*.wav"))
    assert len(audio_files) == 1
    assert "_s1_25" in audio_files[0].name


# ── ACC TTS volume -----------------------------------------------------------


def test_current_tts_volume_defaults_to_installed_env(monkeypatch, tmp_path):
    """The installed default supplies volume until acc volume persists a value."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "TTS_VOLUME_FILE", tmp_path / "tts-volume")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT", "125")

    assert tracker.current_tts_volume_percent() == 125


def test_current_tts_volume_uses_persisted_when_env_unset(monkeypatch, tmp_path):
    """With no env override, the acc-volume persisted value governs."""
    tracker = load_tracker_module()
    volume_file = tmp_path / "tts-volume"
    volume_file.write_text("80%\n", encoding="utf-8")
    monkeypatch.setattr(tracker, "TTS_VOLUME_FILE", volume_file)
    monkeypatch.delenv("AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT", raising=False)

    assert tracker.current_tts_volume_percent() == 80


def test_current_tts_volume_env_overrides_persisted_value(monkeypatch, tmp_path):
    """An explicitly set env var wins over the acc-volume persisted value."""
    tracker = load_tracker_module()
    volume_file = tmp_path / "tts-volume"
    volume_file.write_text("80%\n", encoding="utf-8")
    monkeypatch.setattr(tracker, "TTS_VOLUME_FILE", volume_file)
    monkeypatch.setenv("AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT", "250")

    assert tracker.current_tts_volume_percent() == 250


def test_cmd_volume_sets_status_and_rejects_invalid(monkeypatch, tmp_path, capsys):
    """acc volume reads, writes, and validates the shared TTS volume setting."""
    tracker = load_tracker_module()
    volume_file = tmp_path / "tts-volume"
    monkeypatch.setattr(tracker, "TTS_VOLUME_FILE", volume_file)
    monkeypatch.delenv("AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT", raising=False)

    assert tracker.cmd_volume(argparse.Namespace(value=None)) == 0
    assert capsys.readouterr().out.strip() == "125%"

    assert tracker.cmd_volume(argparse.Namespace(value="80%")) == 0
    assert volume_file.read_text(encoding="utf-8").strip() == "80%"
    assert capsys.readouterr().out.strip() == "80%"

    assert tracker.cmd_volume(argparse.Namespace(value="0")) == 2
    assert volume_file.read_text(encoding="utf-8").strip() == "80%"


def test_tts_volume_percent_converts_to_db_gain():
    """125% volume maps to the decibel gain used by ffmpeg."""
    tracker = load_tracker_module()

    assert tracker.format_gain_db(tracker.tts_volume_percent_to_db(100)) == "0"
    assert tracker.format_gain_db(tracker.tts_volume_percent_to_db(125)) == "1.938"


def test_speak_with_kokoro_applies_volume_gain_and_caches_by_volume(monkeypatch, tmp_path):
    """Kokoro output is amplified using the configured volume percentage."""
    tracker = load_tracker_module()
    codex_home = tmp_path / "codex"
    tts_dir = codex_home / "tts"
    tts_dir.mkdir(parents=True)
    (tts_dir / "kokoro-v1.0.onnx").write_text("", encoding="utf-8")
    (tts_dir / "voices-v1.0.bin").write_text("", encoding="utf-8")
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(tracker, "resolve_uvx", lambda: "/usr/bin/uvx")
    monkeypatch.setattr(tracker, "current_tts_speed", lambda: 1.5)
    monkeypatch.setattr(tracker, "current_tts_volume_percent", lambda: 125)
    monkeypatch.setattr(tracker, "play_audio", lambda path, ignore_silent=False: True)
    calls = []
    gains = []

    def fake_run(cmd, **kwargs):
        """Capture the Kokoro command and create the raw output file."""
        calls.append(cmd)
        Path(cmd[5]).write_text("raw", encoding="utf-8")
        return argparse.Namespace(returncode=0, stderr="")

    def fake_amplify(input_path, output_path, gain_db):
        """Capture gain and create the final output file."""
        gains.append(gain_db)
        output_path.write_text("wav", encoding="utf-8")
        return True

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker, "amplify_audio", fake_amplify)

    assert tracker.speak_with_kokoro("hello", "af_sky", codex_home) is True
    assert calls[0][-2:] == ["--speed", "1.5"]
    assert tracker.format_gain_db(gains[0]) == "1.938"
    audio_files = list((tmp_path / "state" / "voice-cache").glob("*.wav"))
    assert len(audio_files) == 1
    assert "_v125" in audio_files[0].name


def test_amplify_audio_limits_only_when_boosting(monkeypatch, tmp_path):
    """Positive gain is followed by a limiter; attenuation is left unclipped."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    filters = []

    def fake_run(cmd, **kwargs):
        """Capture the ffmpeg -filter:a argument."""
        filters.append(cmd[cmd.index("-filter:a") + 1])
        return argparse.Namespace(returncode=0, stderr="")

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)

    src = tmp_path / "raw.wav"
    out = tmp_path / "out.wav"

    # Boosting (+6 dB ≈ 200%) must brick-wall limit to avoid hard clipping.
    assert tracker.amplify_audio(src, out, 6.021) is True
    assert filters[-1] == "volume=6.021dB,alimiter=limit=0.95:level=false"

    # Attenuating (-6 dB ≈ 50%) cannot clip, so no limiter is added.
    assert tracker.amplify_audio(src, out, -6.021) is True
    assert filters[-1] == "volume=-6.021dB"


# --- Goal-mode default for Local/Qwen launches ------------------------------

def test_agent_metadata_env_qwen_defaults_to_goal_mode(monkeypatch):
    """Local launches run in goal mode by default so unfinished stops continue."""
    monkeypatch.delenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", raising=False)
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("qwen", "/repo", "Example Project", 1)

    assert env["CODEX_AGENT_GOAL_MODE"] == "1"


def test_agent_metadata_env_qwen_goal_mode_can_be_disabled(monkeypatch):
    """The goal-mode default is opt-out via the environment toggle."""
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", "0")
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("qwen", "/repo", "Example Project", 1)

    assert "CODEX_AGENT_GOAL_MODE" not in env


def test_codex_metadata_env_never_sets_goal_mode(monkeypatch):
    """Goal mode is a Local-only workaround; other runtimes are unaffected."""
    monkeypatch.delenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", raising=False)
    tracker = load_tracker_module()

    env = tracker.agent_metadata_env("codex", "/repo", "Example Project", 1)

    assert "CODEX_AGENT_GOAL_MODE" not in env


def test_qa_goal_default_appends_marker_instruction(monkeypatch):
    """A plain qa launch carries the END-hook instruction so the model learns it."""
    monkeypatch.delenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", raising=False)
    monkeypatch.delenv("CODEX_AGENT_GOAL_CONTINUATION", raising=False)
    tracker = load_tracker_module()
    queued = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda prompt: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False: queued.append(prompt) or 127,
    )

    result = tracker.cmd_queue_qwen(tracker.parse_args(["qa", "fix", "tests"]))

    assert result == 127
    assert queued[0].startswith("fix tests")
    assert tracker.GOAL_ACHIEVED_MARKER in queued[0]


def test_apply_qwen_goal_instructions_skips_during_continuation(monkeypatch):
    """Auto-continuations must not re-append the full instruction block."""
    monkeypatch.delenv("AGENT_COMMAND_CENTER_QWEN_GOAL_DEFAULT", raising=False)
    monkeypatch.setenv("CODEX_AGENT_GOAL_CONTINUATION", "1")
    tracker = load_tracker_module()

    assert tracker.apply_qwen_goal_instructions("keep going") == "keep going"


def _write_session(tmp_path, lines):
    """Write a synthetic qwen session log and return its codex-home + id."""
    session_id = "0123abcd-0000-0000-0000-000000000001"
    sessions = tmp_path / "sessions" / "2026" / "06" / "16"
    sessions.mkdir(parents=True, exist_ok=True)
    path = sessions / f"rollout-2026-06-16T00-00-00-{session_id}.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    return str(tmp_path), session_id


def test_cmd_goal_check_reports_achieved_for_marker(monkeypatch, tmp_path, capsys):
    """A final message carrying the END hook is reported as achieved."""
    tracker = load_tracker_module()
    home, session_id = _write_session(
        tmp_path,
        [
            {"type": "event_msg", "payload": {"type": "task_complete",
             "last_agent_message": "Did the work and verified it.\n[[GOAL_ACHIEVED]]"}},
        ],
    )

    rc = tracker.cmd_goal_check(tracker.parse_args(
        ["goal-check", "--session-id", session_id, "--codex-home", home]))

    assert rc == 0
    assert capsys.readouterr().out.strip() == "achieved"


def test_cmd_goal_check_requests_continuation_when_unfinished(monkeypatch, tmp_path, capsys):
    """A final message with no hook and unfinished text requests continuation."""
    tracker = load_tracker_module()
    home, session_id = _write_session(
        tmp_path,
        [
            {"type": "event_msg", "payload": {"type": "task_complete",
             "last_agent_message": "Edited one file. Next I will run the tests."}},
        ],
    )

    rc = tracker.cmd_goal_check(tracker.parse_args(
        ["goal-check", "--session-id", session_id, "--codex-home", home]))

    out = capsys.readouterr().out.splitlines()
    assert rc == 0
    assert out[0] == "continue"
    # The continuation prompt is printed for the wrapper to resume with.
    assert any(tracker.GOAL_ACHIEVED_MARKER in line for line in out[1:])


def test_cmd_goal_check_missing_session_continues(monkeypatch, tmp_path, capsys):
    """An unreadable session (nothing produced) is treated as an interruption."""
    tracker = load_tracker_module()

    rc = tracker.cmd_goal_check(tracker.parse_args(
        ["goal-check", "--session-id", "does-not-exist", "--codex-home", str(tmp_path)]))

    assert rc == 0
    assert capsys.readouterr().out.splitlines()[0] == "continue"
