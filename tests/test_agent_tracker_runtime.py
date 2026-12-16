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


@pytest.mark.parametrize(
    ("prefix", "expected_kind"),
    [
        (".local/share/linux_codex_claude_code_setup/npm", "codex"),
        (".local/codex-qwen", "qwen"),
        (".local/codex-openrouter", "codex"),
        (".local/codex-nvidia", "codex"),
    ],
)
def test_tracker_discovers_fork_binary_processes(monkeypatch, prefix, expected_kind):
    """The process-discovery fallback recognizes every fork-backed runtime."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "read_environ", lambda _pid: {})
    binary = Path.home() / prefix / "bin/codex"

    info = tracker.classify_process({"pid": os.getpid(), "cmdline": [str(binary), "--version"]})

    assert info is not None
    assert info["kind"] == expected_kind


def test_loaded_runtime_sources_are_limited_to_the_dispatcher_directory(tmp_path):
    """The monitor watches ACC modules, not arbitrary imported dependencies."""
    tracker = load_tracker_module()
    runtime_dir = tmp_path / "bin"
    runtime_dir.mkdir()
    dispatcher = runtime_dir / "codex-agent-tracker"
    local_module = runtime_dir / "agent_status_publisher.py"
    external_module = tmp_path / "site-packages" / "external.py"
    external_module.parent.mkdir()
    for path in (dispatcher, local_module, external_module):
        path.write_text("# source\n", encoding="utf-8")

    paths = tracker.loaded_runtime_source_paths(
        script_path=dispatcher,
        modules=[
            SimpleNamespace(__file__=str(local_module)),
            SimpleNamespace(__file__=str(external_module)),
            SimpleNamespace(__file__=None),
        ],
    )

    assert paths == (local_module.resolve(), dispatcher.resolve())


def test_claude_oauth_token_loader_reads_only_a_private_file(monkeypatch, tmp_path):
    """A valid token is added at launch time without changing persisted metadata."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("long-lived-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    logs: list[str] = []
    monkeypatch.setattr(tracker, "append_log", logs.append)

    metadata = {
        "CODEX_AGENT_PROJECT_NAME": "repo",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file),
    }
    loaded = tracker.load_claude_oauth_token(metadata)

    assert metadata == {
        "CODEX_AGENT_PROJECT_NAME": "repo",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file),
    }
    assert loaded["CLAUDE_CODE_OAUTH_TOKEN"] == "long-lived-token"
    assert all("long-lived-token" not in message for message in logs)


def test_claude_oauth_token_loader_rejects_insecure_file(monkeypatch, tmp_path):
    """World-readable token files are ignored rather than passed to Claude."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("long-lived-token\n", encoding="utf-8")
    token_file.chmod(0o644)
    logs: list[str] = []
    monkeypatch.setattr(tracker, "append_log", logs.append)

    loaded = tracker.load_claude_oauth_token(
        {"CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file)}
    )

    assert "CLAUDE_CODE_OAUTH_TOKEN" not in loaded
    assert any("not private" in message for message in logs)


def test_claude_oauth_token_loader_prefers_explicit_environment(monkeypatch, tmp_path):
    """An explicitly supplied token wins and avoids reading the fallback file."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("file-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    loaded = tracker.load_claude_oauth_token(
        {
            "CLAUDE_CODE_OAUTH_TOKEN": "environment-token",
            "CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file),
        }
    )

    assert loaded["CLAUDE_CODE_OAUTH_TOKEN"] == "environment-token"


def test_claude_oauth_token_is_loaded_at_the_child_launch_boundary(monkeypatch, tmp_path):
    """The final native child receives the token without persisting it in metadata."""
    tracker = load_tracker_module()
    token_file = tmp_path / "oauth-token"
    token_file.write_text("child-token\n", encoding="utf-8")
    token_file.chmod(0o600)
    captured: dict[str, object] = {}
    monkeypatch.setattr(tracker, "require_git_project_root", lambda _path: None)
    monkeypatch.setattr(tracker.os, "chdir", lambda _path: None)
    monkeypatch.setattr(tracker, "cmd_start", lambda _args: None)
    monkeypatch.setattr(tracker, "cmd_finish", lambda _args: None)
    monkeypatch.setattr(tracker, "append_log", lambda _message: None)

    def fake_run(command, env, check):
        captured.update(command=command, env=env, check=check)
        return type("Result", (), {"returncode": 0})()

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)

    with pytest.raises(SystemExit) as exc:
        tracker._exec_agent_command_impl(
            "claude",
            "/repo",
            {"CLAUDE_CODE_OAUTH_TOKEN_FILE": str(token_file)},
            ["/usr/bin/claude"],
        )

    assert exc.value.code == 0
    assert captured["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "child-token"


def test_runtime_source_guard_waits_for_a_stable_installed_generation(tmp_path):
    """Partial installer writes do not re-exec until the observed set settles."""
    tracker = load_tracker_module()
    source = tmp_path / "agent_phase_resolve.py"
    source.write_text("generation one\n", encoding="utf-8")
    guard = tracker.RuntimeSourceGuard((source,), stable_polls=2)

    assert guard.reload_required() is False
    source.write_text("generation two is larger\n", encoding="utf-8")
    assert guard.reload_required() is False
    source.write_text("generation three is larger still\n", encoding="utf-8")
    assert guard.reload_required() is False
    assert guard.reload_required() is True


def test_runtime_change_reexec_preserves_monitor_command(monkeypatch, tmp_path):
    """A settled source replacement reimports code in the existing tmux pane."""
    tracker = load_tracker_module()
    dispatcher = tmp_path / "codex-agent-tracker"
    dispatcher.write_text("# installed dispatcher\n", encoding="utf-8")
    calls: list[tuple[str, list[str]]] = []
    logs: list[str] = []

    class ChangedGuard:
        """Guard double reporting one stable installed generation."""

        @staticmethod
        def reload_required() -> bool:
            """Return the stable-change signal."""
            return True

    monkeypatch.setattr(tracker, "append_log", logs.append)
    monkeypatch.setattr(
        tracker.os,
        "execv",
        lambda executable, command: calls.append((executable, list(command))),
    )

    assert tracker.reexec_monitor_if_runtime_changed(
        ChangedGuard(),
        argv=["monitor"],
        executable="/usr/bin/python3",
        script_path=dispatcher,
    ) is True
    assert calls == [
        (
            "/usr/bin/python3",
            ["/usr/bin/python3", str(dispatcher.resolve()), "monitor"],
        )
    ]
    assert logs == [
        "monitor runtime sources changed and settled; re-executing installed tracker"
    ]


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


def test_claude_metadata_uses_pxpipe_when_package_is_detected(monkeypatch):
    """Every Claude handler should inherit the pxpipe base URL by backend kind."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "pxpipe_proxy_available", lambda: True)

    claude_env = tracker.agent_metadata_env("claude", "/repo", "Repo", 1)
    codex_env = tracker.agent_metadata_env("codex", "/repo", "Repo", 1)

    assert claude_env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:47821"
    assert "ANTHROPIC_BASE_URL" not in codex_env


def test_claude_and_codex_alias_families_route_to_their_backends():
    """Launch, resume, all-repo, and commit aliases must keep backend routing."""
    tracker = load_tracker_module()

    for command in ("cca", "ccr", "ccra", "ccc"):
        args = tracker.parse_args([command])
        if command == "ccra":
            assert args.func is tracker.cmd_resume_claude_all
        elif command == "ccr":
            assert args.func is tracker.cmd_resume_claude
        else:
            assert args.func is tracker.cmd_launch_claude

    for command in ("ca", "cr", "cra", "cac"):
        args = tracker.parse_args([command])
        assert args.func is (tracker.cmd_resume_codex if command in {"cr", "cra"} else tracker.cmd_launch_codex)


def test_claude_launch_falls_back_directly_when_pxpipe_cannot_start(monkeypatch):
    """A failed local proxy must not prevent Claude Code from launching."""
    tracker = load_tracker_module()
    calls = []

    class Result:
        """Successful Claude child returned by the subprocess double."""

        returncode = 0

    monkeypatch.setattr(tracker, "ensure_pxpipe_proxy_running", lambda: False)
    monkeypatch.setattr(tracker, "require_git_project_root", lambda path: None)
    monkeypatch.setattr(tracker, "cmd_start", lambda args: 0)
    monkeypatch.setattr(tracker, "cmd_finish", lambda args: 0)
    monkeypatch.setattr(tracker, "append_log", lambda message: calls.append(("log", message)))
    monkeypatch.setattr(tracker.os, "chdir", lambda path: None)
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: calls.append(("run", kwargs["env"])) or Result(),
    )
    env = {
        "ANTHROPIC_BASE_URL": tracker.PXPIPE_PROXY_URL,
        "CODEX__TTS_VOICE": "af_sky",
    }

    with pytest.raises(SystemExit, match="0"):
        tracker.exec_agent_command("claude", "/repo", env, ["claude", "prompt"])

    child_env = next(value for kind, value in calls if kind == "run")
    assert "ANTHROPIC_BASE_URL" not in child_env
    assert any("falling back" in value for kind, value in calls if kind == "log")


def test_voice_label_uses_short_runtime_names():
    """TTS labels should announce short runtime names without project or Agent suffixes."""
    tracker = load_tracker_module()

    assert tracker.voice_label("Codex Agent", "Example Project instance 1", "codex") == "codex"
    assert tracker.voice_label("Local", "Example Project instance 1", "qwen") == "Local"
    assert tracker.voice_label("Grok Agent", "Example Project instance 1", "grok") == "grok"


def test_non_codex_launches_are_tracker_managed(monkeypatch):
    """Claude, Cline, and Grok launchers must register start and finish voices."""
    tracker = load_tracker_module()
    calls = []

    class Result:
        """Completed child-process result returned by the subprocess double."""

        returncode = 7

    monkeypatch.setattr(tracker, "cmd_start", lambda args: calls.append(("start", args)) or 0)
    monkeypatch.setattr(tracker, "cmd_finish", lambda args: calls.append(("finish", args)) or 0)
    monkeypatch.setattr(tracker, "pxpipe_proxy_available", lambda: False)
    monkeypatch.setattr(tracker, "require_git_project_root", lambda path: None)
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: calls.append(("run", command, kwargs)) or Result(),
    )
    monkeypatch.setattr(tracker.os, "chdir", lambda path: None)

    for kind in ("claude", "cline", "grok"):
        calls.clear()
        env = tracker.agent_metadata_env(kind, "/repo", "Repo", 1)
        try:
            tracker.exec_agent_command(kind, "/repo", env, [f"/{kind}", "prompt"])
        except SystemExit as exc:
            assert exc.code == 7
        else:
            raise AssertionError("tracked launcher should exit with the child status")

        assert [entry[0] for entry in calls] == ["start", "run", "finish"]
        start_args = calls[0][1]
        child_env = calls[1][2]["env"]
        finish_args = calls[2][1]
        assert start_args.kind == kind
        assert start_args.voice == env["CODEX__TTS_VOICE"]
        assert start_args.project_name == "Repo"
        assert child_env["CODEX_AGENT_RUN_ID"] == start_args.token
        assert child_env["ATTS_LIFECYCLE_TRACKED"] == "1"
        assert finish_args.token == start_args.token
        assert finish_args.status == 7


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


def test_launch_agent_passes_project_metadata_for_qa_and_ca(monkeypatch):
    """Local and Codex launch environments should all include project metadata."""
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
    env = tracker.agent_metadata_env("qwen", "/repo/example_project", "Example Project", 1)
    launches.append(("qwen", env))

    assert {kind for kind, _env in launches} == {"codex", "qwen"}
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
        "--yolo",
        "-m",
        tracker.CODEX_DEFAULT_MODEL,
        "-c",
        'model_reasoning_effort="xhigh"',
        "--cd",
        "/repo",
        "resume",
        "continue",
    ]


def test_launch_agent_filters_global_programming_skills_when_ca_is_disabled(monkeypatch, tmp_path):
    """CA's disabled state must reach Codex even when skills are global."""
    tracker = load_tracker_module()
    launched = {}
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"programming_prompts": {"ca": False}}),
        encoding="utf-8",
    )
    programming_skill = tmp_path / "programming-prompts" / "skills" / "general-programming-guidelines" / "SKILL.md"
    programming_skill.parent.mkdir(parents=True)
    programming_skill.write_text("---\nname: general-programming-guidelines\n---\n", encoding="utf-8")
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(tmp_path / "programming-prompts"))
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("codex", "probe")

    command = launched["command"]
    assert command[:2] == [tracker.AGENT_TYPES["codex"]["command"], "--yolo"]
    assert command[2] == "-c"
    assert command[3].startswith("skills.config=")
    assert "general-programming-guidelines" in command[3]
    assert command[-1] == "probe"


@pytest.mark.parametrize(
    ("kind", "harness"),
    [("codex", "ca"), ("api", "ca"), ("qwen", "qa"), ("openrouter", "oa"), ("nvidia", "na")],
)
def test_codex_launch_filter_keeps_installer_owned_skills(monkeypatch, tmp_path, kind, harness):
    """Keep installer-owned Codex skills available independently of ACC policy toggles.

    Parameters: monkeypatch - runtime patcher; tmp_path - isolated files; kind - runtime kind; harness - corresponding ACC harness.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path} kind={kind} harness={harness}")
    tracker = load_tracker_module()
    home = tmp_path / "home"
    prompts = tmp_path / "prompts"
    installed = home / ".agents/skills/programming-prompts"
    installed.mkdir(parents=True)
    native_names = {"ssh-vm", "init-project", "setup-repository-guidelines"}
    policy_names = {"general-programming-guidelines", "policy-only", "different-source"}
    for name in sorted(native_names | policy_names):
        directory = prompts / "skills" / name
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
        if name in native_names:
            (installed / name).symlink_to(directory, target_is_directory=True)
    unrelated = installed / "different-source"
    unrelated.mkdir()
    (unrelated / "SKILL.md").write_text("unrelated skill")

    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({
        "programming_prompts": {
            "versions": {"original": {harness: False}},
            "skills": {"original": {"ssh-vm": {"enabled": {harness: False}}}},
        },
    }))
    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.delenv(tracker.RATE_LIMIT_PROBE_ENV, raising=False)

    flag, value = tracker.programming_prompt_launch_args(kind)
    assert flag == "-c"
    assert tomllib.loads(value)["skills"]["config"] == [
        {"name": name, "enabled": False} for name in sorted(policy_names)
    ]
    assert tracker.programming_prompt_launch_args(kind, no_skills=True) == []
    print(None)


def test_launch_agent_preserves_prompt_with_native_skill_delivery(monkeypatch, tmp_path):
    """Keep the user's prompt intact when skills are delivered through native files.

    Parameters: monkeypatch - runtime patcher; tmp_path - isolated skill/settings files.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}, tmp_path={tmp_path}')
    tracker = load_tracker_module()
    launched = {}
    prompts = tmp_path / "programming-prompts"
    source = (
        prompts
        / "programming_prompt_rewritten_with_evals"
        / "prompts"
        / "programming-skills"
        / "srp"
        / "SKILL.md"
    )
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: srp\n---\n# SRP\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "programming_prompts": {
                    "skills": {"v2": {"srp": {"enabled": {"ca": True}}}}
                }
            }
        ),
        encoding="utf-8",
    )
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction.
        Parameters: none.
        Returns: the yielded mutable tracker state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "active_project_instance_number",
        lambda state, path, kind: 1,
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"command": command}
        ),
    )

    before = settings.read_bytes()
    tracker.launch_agent("codex", "/goal fix the bug")

    prompt = launched["command"][-1]
    assert prompt == '/goal fix the bug'
    assert settings.read_bytes() == before
    print(None)


def test_launch_agent_no_skills_preserves_vanilla_prompt_and_skill_config(
    monkeypatch, tmp_path
):
    """The no-skills option bypasses ACC prompt and native skill adjustments."""
    tracker = load_tracker_module()
    launched = {}
    prompts = tmp_path / "programming-prompts"
    source = prompts / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skills" / "srp" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: srp\n---\n# SRP\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "programming_prompts": {
                    "ca": False,
                    "skills": {"v2": {"srp": {"enabled": {"ca": True}}}},
                }
            }
        ),
        encoding="utf-8",
    )
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"command": command}),
    )

    tracker.launch_agent("codex", "/goal fix the bug", no_skills=True)

    command = launched["command"]
    assert not any("skills.config=" in item for item in command)
    assert command[-1] == "/goal fix the bug"


@pytest.mark.parametrize(
    "command",
    (
        "ca", "oa", "na", "nr", "cca", "cla", "clr", "ga", "gr",
        "cr", "ccr", "cra", "qa", "qr", "qra", "cac", "ccc", "clac",
        "gac", "oca", "ocr", "ocac", "qac",
    ),
)
def test_no_skills_flag_is_available_across_harness_commands(command):
    """Every prompt-bearing harness family accepts -ns before its prompt."""
    tracker = load_tracker_module()

    args = tracker.parse_args([command, "-ns", "fix", "the", "tests"])

    assert args.no_skills is True
    assert args.prompt == ["fix", "the", "tests"]


@pytest.mark.parametrize(
    ("goal_flags", "expected_prompt"),
    (([], "/goal fix the bug"), (["-ng"], "fix the bug")),
)
def test_no_skills_keeps_default_goal_unless_no_goal_is_requested(
    monkeypatch, goal_flags, expected_prompt
):
    """-ns is independent of the normal goal default and -ng override."""
    tracker = load_tracker_module()
    launched = {}
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda _args: None)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda _title: None)
    monkeypatch.setattr(
        tracker,
        "summarized_prompt_title",
        lambda prompt, *_args, **_kwargs: prompt,
    )
    monkeypatch.setattr(tracker, "launch_note_text", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(
            {"kind": kind, "prompt": prompt, "kwargs": kwargs}
        ) or 0,
    )

    args = tracker.parse_args(["ca", "-ns", *goal_flags, "fix", "the", "bug"])
    assert tracker.cmd_launch_codex(args) == 0

    assert launched["prompt"] == expected_prompt
    assert launched["kwargs"]["no_skills"] is True


def test_launch_agent_keeps_clean_prompt_for_focused_copy(monkeypatch):
    """The registry copy payload excludes ACC's skill annotations."""
    tracker = load_tracker_module()
    launched = {}
    monkeypatch.setenv("ACC_CODEX_INSTANCE", "1")
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(
        tracker,
        "annotate_agent_prompt",
        lambda _kind, prompt, *, no_skills=False: f"{prompt}\n\nmanaged skill block",
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "command": command}
        ),
    )

    result = tracker.launch_agent("codex", "fix this in Cursor")

    assert result == 127
    command = launched["command"]
    assert command[-1].endswith("managed skill block")
    assert command.copy_prompt == "fix this in Cursor"


@pytest.mark.parametrize("kind", ["codex", "openrouter", "nvidia", "api"])
def test_codex_style_resumes_pin_default_project(monkeypatch, kind):
    """Every hosted Codex runtime must override a transcript's saved cwd."""
    tracker = load_tracker_module()
    launched = {}
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
        yield state

    monkeypatch.setattr(tracker, "resolve_resume_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker, "active_project_instance_number", lambda state, path, runtime: 1
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda runtime, project_path, env, command: launched.update(
            {"project_path": project_path, "command": command}
        ),
    )

    tracker.launch_agent(kind, "continue work", resume=True)

    assert launched["project_path"] == "/repo"
    resume_index = launched["command"].index("resume")
    assert launched["command"][resume_index - 2 : resume_index] == ["--cd", "/repo"]
    assert launched["command"][resume_index + 1 :] == ["continue work"]


def test_grok_interactive_launch_uses_positional_prompt(monkeypatch):
    """A ga launch must seed the TUI instead of selecting headless single mode."""
    tracker = load_tracker_module()
    launched = {}
    state = {"agents": {}, "qwen_queue": [], "settings": {}}

    @contextmanager
    def fake_locked_state():
        """Provide isolated tracker state for command construction."""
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

    tracker.launch_agent("grok", "hi", interactive=True)

    assert launched["command"] == [
        tracker.AGENT_TYPES["grok"]["command"],
        "--permission-mode",
        "bypassPermissions",
        "hi",
    ]
    assert "--always-approve" not in launched["command"]
    assert "--single" not in launched["command"]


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
    assert calls[0][1]["timeout"] == 1
    assert calls[1][1]["timeout"] == 1
    assert tracker.sys.stdout.getvalue() == ""


def test_terminal_prompt_title_falls_back_when_kitty_rpc_times_out(monkeypatch, tmp_path):
    """A hung Kitty RPC must not block the tracker state lock indefinitely."""
    tracker = load_tracker_module()
    terminal = tmp_path / "terminal"
    terminal.write_text("", encoding="utf-8")
    monkeypatch.setattr(tracker.sys, "stdout", io.StringIO())
    monkeypatch.setenv("TERM", "xterm-kitty")
    monkeypatch.setattr(tracker.shutil, "which", lambda command: "/usr/bin/kitty")
    monkeypatch.setattr(
        tracker.subprocess,
        "run",
        lambda command, **kwargs: (_ for _ in ()).throw(tracker.subprocess.TimeoutExpired(command, kwargs["timeout"])),
    )

    tracker.set_terminal_prompt_title(
        "follow up prompt",
        kitty_window_id="73",
        terminal_device=str(terminal),
    )

    assert terminal.read_text(encoding="utf-8") == "\033]2;follow up prompt\007"


def test_prompt_title_with_git_context_includes_project_and_commit(monkeypatch):
    """Commit-mode titles should keep the project name and Git summary visible."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker_project_context, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(
        tracker_project_context,
        "git_summary_for_project",
        lambda project_path="": "main abc1234",
    )

    assert tracker_project_context.prompt_title_with_git_context("fix tests", "/repo/example") == (
        "fix tests · Project X · main abc1234"
    )


def test_session_attach_passes_restored_title_to_terminal_setter(monkeypatch):
    """Notes-owned attaches must retitle their existing provider window."""
    tracker = load_tracker_module()
    captured = {}
    monkeypatch.setenv("PHRASE_AUTOMATION_NOTES_FILE", "/tmp/notes.json")

    def fake_attach(session_id, **kwargs):
        captured["session_id"] = session_id
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(tracker, "attach_session", fake_attach)

    assert tracker._attach_session_with_restore("session-1") == 0
    assert captured["session_id"] == "session-1"
    assert captured["terminal_title_setter"] is tracker.set_terminal_prompt_title


def test_raw_cli_session_attach_spawns_branded_window_and_closes_source(monkeypatch):
    """A direct shell attach must leave the generic Kitty class behind."""
    tracker = load_tracker_module()
    calls: list[str] = []
    monkeypatch.delenv("PHRASE_AUTOMATION_NOTES_FILE", raising=False)
    monkeypatch.delenv("PHRASE_AUTOMATION_IN_PROGRESS_NOTE_ID", raising=False)
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setattr(
        tracker,
        "_attach_session_in_new_terminal_with_restore",
        lambda session_id: calls.append(f"attach:{session_id}") or 0,
    )
    monkeypatch.setattr(
        tracker_sessions,
        "close_launching_kitty_window",
        lambda: calls.append("close") or True,
    )

    assert tracker._attach_session_with_restore("session-2") == 0
    assert calls == ["attach:session-2", "close"]


def test_new_terminal_restore_routes_to_workspace_monitor(monkeypatch):
    """ACC-owned reopen windows must use the recorded workspace monitor."""
    tracker = load_tracker_module()
    captured: dict[str, object] = {}

    def fake_attach(session_id, **kwargs):
        """Capture the restore options without opening a terminal."""
        captured["session_id"] = session_id
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(tracker_sessions, "attach_session_in_new_terminal", fake_attach)

    assert tracker._attach_session_in_new_terminal_with_restore("session-3") == 0
    assert captured["session_id"] == "session-3"
    assert captured["route_monitor"] is True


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

    # Retitling now shows the "AI description - worktree"
    # identity the TUI bars no longer carry. "/project" is not a real Git
    # checkout in the test, so both labels fall back to its basename — and the
    # composer replaces the duplicated worktree segment with "no worktree".
    assert titled == [
        (
            "fix the follow up - no worktree",
            {"kitty_window_id": "91", "terminal_device": ""},
        )
    ]
    assert state["agents"]["codex-run"]["task_description"] == "fix the follow up"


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

    @contextmanager
    def fake_locked_state():
        """Share the watched state with the hook command."""
        yield state

    monkeypatch.setattr(tracker, "announce_finish_once", fake_announce_finish_once)
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)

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

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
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

    @contextmanager
    def fake_locked_state():
        """Provide the tracker state used by cmd_turn_complete."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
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

    @contextmanager
    def fake_locked_state():
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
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

    @contextmanager
    def fake_locked_state():
        """Provide the tracker state used by the turn commands."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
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


def test_queue_commands_log_state_transitions(monkeypatch):
    """Manual queue operations should leave observable tracker events."""
    tracker = load_tracker_module()
    logged = []
    state = {
        "agents": {},
        "qwen_queue": [
            {"id": "queued-1", "status": "queued"},
            {"id": "done-1", "status": "done"},
            {"id": "failed-1", "status": "failed"},
        ],
        "settings": {},
    }

    @contextmanager
    def fake_locked_state():
        """Provide mutable queue state for command handlers."""
        yield state

    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "append_log", logged.append)

    assert tracker.cmd_queue_cancel(type("Args", (), {"id": "queued-1"})()) == 0
    assert tracker.cmd_queue_retry(type("Args", (), {"id": "failed-1"})()) == 0
    assert tracker.cmd_queue_clear_done(type("Args", (), {})()) == 0

    assert any("queue cancel queued-1" in entry for entry in logged)
    assert any("queue retry failed-1" in entry for entry in logged)
    assert any("queue clear done removed=2" in entry for entry in logged)


def test_mark_running_queue_done_logs_orphan_transition(monkeypatch):
    """Automatic queue completion should record the orphaned running item."""
    tracker = load_tracker_module()
    logged = []
    state = {
        "agents": {},
        "qwen_queue": [
            {
                "id": "running-1",
                "status": "running",
                "started_at": "2026-06-10T12:00:00+00:00",
            }
        ],
    }
    monkeypatch.setattr(tracker, "append_log", logged.append)
    monkeypatch.setattr(
        tracker,
        "datetime",
        type(
            "FakeDateTime",
            (),
            {
                "fromisoformat": staticmethod(datetime.fromisoformat),
                "now": staticmethod(lambda tz=None: datetime.fromisoformat("2026-06-10T12:00:30+00:00")),
            },
        ),
    )

    tracker.mark_running_queue_done(state)

    assert state["qwen_queue"][0]["status"] == "done"
    assert any("queue orphan done running-1" in entry for entry in logged)


def test_ca_passes_reasoning_separately_from_prompt(monkeypatch):
    """The ca reasoning selection should not be included in the AI prompt."""
    tracker = load_tracker_module()
    launched = {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False, reasoning_effort=None, **kwargs: launched.update(
            {
                "kind": kind,
                "prompt": prompt,
                "resume": resume,
                "reasoning_effort": reasoning_effort,
            }
        )
        or 127,
    )

    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    args = type("Args", (), {"prompt": ["hello"], "reasoning_effort": "medium"})()
    result = tracker.cmd_launch_codex(args)

    assert result == 127
    assert launched == {
        "kind": "codex",
        "prompt": "hello",
        "resume": False,
        "reasoning_effort": "medium",
    }


@pytest.mark.parametrize("harness, handler", [("ca", "launch_agent"), ("qa", "queue_qwen_turn")])
def test_launch_sets_terminal_title_from_deferred_summary(monkeypatch, harness, handler):
    """Show the neutral title immediately and publish the cached label later.

    Parameters: monkeypatch - mock summary, process and terminal operations;
        harness - public launcher; handler - mocked native dispatch.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} harness={harness} handler={handler}", file=sys.stderr)
    tracker = load_tracker_module()
    titled = []
    workers = []
    summarized = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda title, **_kw: titled.append(title))
    monkeypatch.setattr(tracker, "kitty_description_executable", lambda: "/fake/description")
    monkeypatch.setattr(tracker, "subprocess", SimpleNamespace(**{
        **vars(tracker.subprocess),
        "Popen": lambda command, **kwargs: workers.append((command, kwargs)),
    }))
    monkeypatch.setattr(
        tracker, "external_kitty_description",
        lambda prompt, _project: summarized.append(prompt)
        or {"status": tracker.STATUS_OK, "label": "Fix tests"},
    )
    monkeypatch.setattr(tracker, handler, lambda *args, **kwargs: 127)

    assert tracker.main([harness, "fix", "tests"]) == 127
    assert titled == ["Task - no worktree"]
    assert summarized == []
    (command, worker_options), = workers
    assert worker_options["start_new_session"]
    owner = worker_options["env"]["ACC_LAUNCH_TITLE_OWNER"]
    monkeypatch.setenv("ACC_LAUNCH_TITLE_OWNER", owner)
    assert tracker.main(command[1:]) == 0
    assert summarized == ["fix tests"]
    assert titled == ["Task - no worktree", "Fix tests - no worktree"]
    assert tracker.read_project_feature_label("/repo", tracker.launch_feature_key()) == "Fix tests"
    monkeypatch.setenv("ACC_LAUNCH_TITLE_OWNER", f"{os.getpid()}:0")
    assert tracker.main(command[1:]) == 0
    assert titled == ["Task - no worktree", "Fix tests - no worktree"]
    print(None, file=sys.stderr)


def test_codex_title_override_uses_trailing_multiword_title_without_summarizing(monkeypatch):
    """Use a supplied trailing title without invoking AI summarization.

    Parameters: monkeypatch - pytest fixture for replacing external effects.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_tracker_module()
    titled = []
    stored = []
    launched = {}
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda _args: None)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", titled.append)
    monkeypatch.setattr(tracker, "build_window_title", lambda label, _path: label)
    monkeypatch.setattr(tracker, "read_project_feature_label", lambda *_args: "")
    monkeypatch.setattr(
        tracker,
        "store_project_feature_label",
        lambda path, label, key: stored.append((path, label, key)),
    )
    monkeypatch.setattr(
        tracker,
        "external_kitty_description",
        lambda *_args, **_kwargs: pytest.fail("AI title summarization must be skipped"),
    )
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "title-session")
    monkeypatch.setattr(tracker, "launch_note_text", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **_kwargs: launched.update(kind=kind, prompt=prompt) or 0,
    )

    args = tracker.parse_args(
        ["ca", "repair", "the", "test", "-t", "uSER", "picked", "title"]
    )
    assert args.prompt == ["repair", "the", "test"]
    assert args.title_override == "uSER picked title"
    assert tracker.run_cli(args) == 0

    assert launched == {"kind": "codex", "prompt": "repair the test"}
    assert titled == ["USER picked title"]
    assert stored == [("/repo", "USER picked title", "title-session")]
    print(None, file=sys.stderr)


def test_empty_trailing_title_override_keeps_summary_generation(monkeypatch):
    """An empty trailing title leaves the generated-summary path active.

    Parameters: monkeypatch - pytest fixture for replacing external effects.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}", file=sys.stderr)
    tracker = load_tracker_module()
    titled = []
    workers = []
    launched = {}
    monkeypatch.setattr(tracker, "apply_codex_instance_arg", lambda _args: None)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", titled.append)
    monkeypatch.setattr(tracker, "build_window_title", lambda label, _path: label)
    monkeypatch.setattr(tracker, "normalize_task_description", lambda prompt: prompt)
    monkeypatch.setattr(tracker, "read_project_feature_label", lambda *_args: "")
    monkeypatch.setattr(tracker, "kitty_description_executable", lambda: "/fake/description")
    monkeypatch.setattr(tracker.subprocess, "Popen", lambda command, **_kw: workers.append(command))
    monkeypatch.setattr(tracker, "launch_feature_key", lambda: "title-session")
    monkeypatch.setattr(tracker, "launch_note_text", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **_kwargs: launched.update(kind=kind, prompt=prompt) or 0,
    )

    args = tracker.parse_args(["ca", "repair", "the", "test", "-t"])
    assert args.prompt == ["repair", "the", "test"]
    assert args.title_override == ""
    assert tracker.run_cli(args) == 0

    assert launched == {"kind": "codex", "prompt": "repair the test"}
    assert len(workers) == 1
    assert workers[0][1:3] == ["title", "--prompt=repair the test"]
    assert titled == [tracker.TITLE_PENDING_SUMMARY]
    print(None, file=sys.stderr)


def test_resume_prompt_keeps_trailing_title_like_tokens():
    """Keep title-like tokens in resume prompts that do not summarize titles.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none", file=sys.stderr)
    tracker = load_tracker_module()

    args = tracker.parse_args(["cr", "continue", "-t", "keep title literal"])

    assert args.prompt == ["continue", "-t", "keep title literal"]
    assert not hasattr(args, "title_override")
    print(None, file=sys.stderr)


def test_qa_goal_preserves_goal_prefix_for_local_activation(monkeypatch):
    """Local goal shortcuts should reach activation with /goal at the prompt start."""
    tracker = load_tracker_module()
    queued = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda prompt: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False, **kwargs: queued.append(prompt) or 127,
    )

    result = tracker.cmd_queue_qwen(tracker.parse_args(["qa", "-g", "fix", "tests"]))

    assert result == 127
    assert queued == ["/goal fix tests"]


def test_qa_literal_goal_prompt_is_preserved(monkeypatch):
    """A literal qa /goal prompt should not be stripped or rewritten."""
    tracker = load_tracker_module()
    queued = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda prompt: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        lambda prompt, resume=False, **kwargs: queued.append(prompt) or 127,
    )

    result = tracker.cmd_queue_qwen(tracker.parse_args(["qa", "/goal", "fix", "tests"]))

    assert result == 127
    assert queued == ["/goal fix tests"]


def test_ca_parser_accepts_gpt6_max_and_ultra_effort():
    """ca/na/nr/cr expose the GPT-6 -max/-ultra reasoning flags."""
    tracker = load_tracker_module()
    for sub in ("ca", "na", "nr", "cr"):
        low = tracker.parse_args([sub, "-l", "fix"])
        assert low.reasoning_effort == "low"
        max_args = tracker.parse_args([sub, "-max", "fix"])
        assert max_args.reasoning_effort == "max"
        ultra_args = tracker.parse_args([sub, "-ultra", "fix"])
        assert ultra_args.reasoning_effort == "ultra"
    # oa stays on the low/medium/high ladder (OpenRouter catalog has no max/ultra).
    assert tracker.parse_args(["oa", "-xh", "fix"]).reasoning_effort == "xhigh"


def test_reasoning_effort_accepts_spelled_out_aliases_for_all_launchers():
    """Every reasoning launcher accepts single- and double-dash long aliases."""
    tracker = load_tracker_module()
    supported = {
        "ca": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "oa": ("low", "medium", "high", "xhigh"),
        "na": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "nr": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "cr": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "cca": ("low", "medium", "high", "xhigh", "max"),
        "ccr": ("low", "medium", "high", "xhigh"),
        "cra": ("low", "medium", "high", "xhigh"),
        "cla": ("low", "medium", "high", "xhigh"),
        "clr": ("low", "medium", "high", "xhigh"),
        "ga": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "gr": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "gra": ("low", "medium", "high", "xhigh", "max", "ultra"),
        "cac": ("low", "medium", "high", "xhigh"),
        "ccc": ("low", "medium", "high", "xhigh"),
        "clac": ("low", "medium", "high", "xhigh"),
        "gac": ("low", "medium", "high", "xhigh", "max", "ultra"),
    }

    aliases = {
        "low": ("-l", "-low", "--low"),
        "medium": ("-m", "-medium", "--medium"),
        "high": ("-h", "-high", "--high"),
        "xhigh": ("-xh", "-xhigh", "--xhigh"),
        "max": ("-max", "--max"),
        "ultra": ("-ultra", "--ultra"),
    }
    for command, efforts in supported.items():
        for effort in efforts:
            for flag in aliases[effort]:
                args = tracker.parse_args([command, flag, "do", "it"])
                assert args.reasoning_effort == effort, (command, flag)
                assert args.prompt == ["do", "it"]


def test_opencode_variants_accept_spelled_out_aliases():
    """OpenCode's existing high/max variants accept their long aliases too."""
    tracker = load_tracker_module()
    for command in ("oca", "ocr", "ocac"):
        for flag, variant in (
            ("-h", "high"),
            ("-high", "high"),
            ("--high", "high"),
            ("-xh", "max"),
            ("-xhigh", "max"),
            ("--xhigh", "max"),
            ("-max", "max"),
            ("--max", "max"),
        ):
            args = tracker.parse_args([command, flag, "do", "it"])
            assert args.opencode_variant == variant, (command, flag)
            assert args.prompt == ["do", "it"]


def test_tracker_parser_accepts_goal_and_supergoal_shortcuts():
    """Command-line flags should be recognized before the REMAINDER prompt.

    Parameters: none.
    Returns: None.
    """
    print(f"parameters=none")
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
    assert args.reasoning_effort == "medium"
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
    print(None)


def test_copy_prompt_parser_reuses_goal_controls():
    """The clipboard front-end accepts the shared goal toggle and prompt shape."""
    tracker = load_tracker_module()

    args = tracker.parse_args(["cap", "-ng", "copy", "this", "prompt"])

    assert args.func is tracker.cmd_copy_prompt
    assert args.no_goal is True
    assert args.prompt == ["copy", "this", "prompt"]

    assert tracker.parse_args(["cap", "-g", "copy"]).goal is True
    supergoal_args = tracker.parse_args(["cap", "-sg", "copy", "this"])
    assert supergoal_args.supergoal_repo == tracker.SUPERGOAL_DEFAULT_PROMPT_TOKEN
    assert supergoal_args.prompt == ["copy", "this"]


def test_copy_prompt_without_arguments_reads_interactive_stdin(monkeypatch):
    """Bare cap reads a TTY prompt before applying the default goal prefix."""
    tracker = load_tracker_module()
    copied = []
    notified = []

    class TtyTextIO(io.StringIO):
        """String-backed TTY used to test the generated bare-command path."""

        def isatty(self):
            """Make prompt resolution use stdin instead of its pipe error."""
            return True

    monkeypatch.setattr(tracker.sys, "stdin", TtyTextIO("from interactive stdin"))
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(
        tracker,
        "copy_prompt_to_clipboard",
        lambda prompt: copied.append(prompt) or True,
    )
    monkeypatch.setattr(tracker, "notify_prompt_copied", lambda: notified.append(True) or True)

    result = tracker.cmd_copy_prompt(tracker.parse_args(["cap"]))

    assert result == 0
    assert copied == ["/goal from interactive stdin"]
    assert notified == [True]


def test_copy_prompt_copies_final_prompt_and_notifies(monkeypatch):
    """cap copies the goal-normalized prompt and shows one desktop notification."""
    tracker = load_tracker_module()
    calls = []
    logs = []

    def fake_which(name):
        return {
            "wl-copy": None,
            "xclip": "/usr/bin/xclip",
            "xsel": None,
            "notify-send": "/usr/bin/notify-send",
        }.get(name)

    def fake_run(command, **kwargs):
        calls.append((command, kwargs.get("input")))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(tracker.shutil, "which", fake_which)
    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker, "append_log", logs.append)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)

    result = tracker.cmd_copy_prompt(tracker.parse_args(["cap", "copy", "this"]))

    assert result == 0
    assert calls == [
        (["/usr/bin/xclip", "-selection", "clipboard"], "/goal copy this"),
        (
            ["/usr/bin/notify-send", "--app-name=Agent Command Center", "Prompt copied", "The prompt has been copied to the clipboard."],
            None,
        ),
    ]
    assert any("prompt copied to clipboard length=15" in message for message in logs)


def test_copy_prompt_reports_missing_clipboard_backend(monkeypatch, capsys):
    """cap fails clearly when no supported clipboard command is installed."""
    tracker = load_tracker_module()
    logs = []

    monkeypatch.setattr(tracker.shutil, "which", lambda _name: None)
    monkeypatch.setattr(tracker, "append_log", logs.append)

    result = tracker.cmd_copy_prompt(tracker.parse_args(["cap", "copy", "this"]))

    assert result == 1
    assert "clipboard command not found" in capsys.readouterr().err
    assert any("clipboard copy unavailable" in message for message in logs)


def test_goal_default_on_prefixes_without_flag(monkeypatch):
    """With goal-default on (the default), launches auto-prefix /goal."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    args = tracker.parse_args(["ca", "fix", "tests"])
    assert tracker.should_prefix_goal(args, False) is True


@pytest.mark.parametrize(("goal_flags", "expected_prompt"), (
    ([], "/goal fix the bug"), (["-ng"], "fix the bug"), (["-g"], "/goal fix the bug"),
))
def test_antigravity_launches_default_to_goal(monkeypatch, goal_flags, expected_prompt):
    """aa/ag always run the prompt as a goal unless -ng opts out for one run.

    Parameters: monkeypatch - stub fixture; goal_flags - extra goal toggles;
        expected_prompt - prompt the native launcher must receive.
    Returns: None.
    """
    tracker = load_tracker_module()
    launched = {}
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args: None)
    monkeypatch.setattr(
        tracker, "launch_agent",
        lambda kind, prompt, **kwargs: launched.update(
            {"kind": kind, "prompt": prompt, "kwargs": kwargs}) or 0,
    )
    for command in ("aa", "ag"):
        args = tracker.parse_args([command, *goal_flags, "fix", "the", "bug"])
        assert tracker.cmd_launch_antigravity(args) == 0
        assert launched["kind"] == "antigravity"
        assert launched["prompt"] == expected_prompt
    print(None)


def test_antigravity_goal_never_double_prefixed_and_bare_stays_empty(monkeypatch):
    """An explicit /goal prompt is kept as-is and a bare aa sends no prompt.

    Parameters: monkeypatch - stub fixture.
    Returns: None.
    """
    tracker = load_tracker_module()
    launched = {}
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    monkeypatch.setattr(tracker, "resolve_project_root", lambda: "/repo")
    monkeypatch.setattr(tracker, "set_launch_prompt_title", lambda *args: None)
    monkeypatch.setattr(
        tracker, "launch_agent",
        lambda kind, prompt, **kwargs: launched.update({"prompt": prompt}) or 0,
    )
    assert tracker.cmd_launch_antigravity(tracker.parse_args(["aa", "/goal already a goal"])) == 0
    assert launched["prompt"] == "/goal already a goal"
    assert tracker.cmd_launch_antigravity(tracker.parse_args(["aa"])) == 0
    assert launched["prompt"] == ""
    print(None)


def test_no_goal_flag_suppresses_default(monkeypatch):
    """The -ng flag turns auto-/goal off for a single invocation."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    for command in ("ca", "cca", "ga", "qa", "cr", "qr"):
        args = tracker.parse_args([command, "-ng", "do", "it"])
        assert args.no_goal is True
        assert tracker.should_prefix_goal(args, False) is False


def test_goal_default_off_requires_explicit_flag(monkeypatch):
    """With goal-default off, only an explicit -g re-enables the prefix."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    assert tracker.should_prefix_goal(tracker.parse_args(["ca", "hi"]), False) is False
    assert tracker.should_prefix_goal(tracker.parse_args(["ca", "-g", "hi"]), False) is True


def test_goal_and_no_goal_are_mutually_exclusive():
    """-g and -ng cannot be combined."""
    tracker = load_tracker_module()
    with pytest.raises(SystemExit):
        tracker.parse_args(["ca", "-g", "-ng", "hi"])


def test_commit_mode_ignores_goal_default(monkeypatch):
    """Commit flows only opt into /goal explicitly, never via the default."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    assert tracker.should_prefix_goal(tracker.parse_args(["cac", "msg"]), False) is False
    assert tracker.should_prefix_goal(tracker.parse_args(["cac", "-g", "msg"]), False) is True


def test_prefix_goal_does_not_double_prefix():
    """A prompt already starting with /goal must not be re-prefixed."""
    tracker = load_tracker_module()
    assert tracker.prefix_goal("do it") == "/goal do it"
    assert tracker.prefix_goal("/goal do it") == "/goal do it"


def test_goal_default_setting_round_trips(tmp_path, monkeypatch):
    """goal-default on/off persists to disk and drives goal_default_enabled."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(tracker, "STATE_DIR", tmp_path)
    assert tracker.goal_default_enabled() is True  # default on
    tracker.set_goal_default(False)
    assert tracker.goal_default_enabled() is False
    tracker.set_goal_default(True)
    assert tracker.goal_default_enabled() is True


def test_commit_alias_parser_accepts_flags():
    """Commit aliases should keep their special shortcuts and commit mode on."""
    tracker = load_tracker_module()

    args = tracker.parse_args(["cac", "-g", "fix", "tests"])
    assert args.commit_mode is True
    assert args.goal is True
    assert args.reasoning_effort == "low"
    assert args.prompt == ["fix", "tests"]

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


def test_commit_aliases_apply_workflow_and_project_titles(monkeypatch):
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
        "git_repo_root_name",
        lambda path: "example",
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "example-wt",
    )
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", titled.append)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: f"enriched:{prompt}")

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

    for alias, kind in (("cac", "codex"), ("ccc", "claude")):
        args = tracker.parse_args([alias, "fix", "tests"])
        assert args.commit_mode is True
        result = getattr(tracker, f"cmd_launch_{kind}")(args)
        assert result == 127

    args = tracker.parse_args(["qac", "fix", "tests"])
    result = tracker.cmd_queue_qwen(args)
    assert result == 127

    expected_title = "fix tests - example-wt"
    expected_prompt = "/skill commit\nfix tests"
    claude_prompt = f"{tracker.CLAUDE_COMMIT_INSTRUCTION}\n\nAdditional context: fix tests"
    completion_message = "Project X commit complete"
    assert titled == [expected_title] * 3

    for kind, prompt, resume, reasoning_effort, kwargs in launched:
        assert kind in {"codex", "claude"}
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
    """`cac`/`ccc` with no prompt should auto-run the commit skill on the cwd repo."""
    tracker = load_tracker_module()
    launched = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo/example")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Project X")
    monkeypatch.setattr(tracker, "git_summary_for_project", lambda project_path="": "main abc1234")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)

    def fake_launch_agent(kind, prompt, resume=False, reasoning_effort=None, **kwargs):
        """Record the launch invocation and return a sentinel exit code."""
        launched.append((kind, prompt, kwargs))
        return 127

    monkeypatch.setattr(tracker, "launch_agent", fake_launch_agent)

    for alias, kind in (("cac", "codex"), ("ccc", "claude")):
        args = tracker.parse_args([alias])
        assert args.commit_mode is True
        result = getattr(tracker, f"cmd_launch_{kind}")(args)
        assert result == 127

    assert len(launched) == 2
    for kind, prompt, kwargs in launched:
        if kind == "claude":
            assert prompt == tracker.CLAUDE_COMMIT_INSTRUCTION
        else:
            assert prompt == "/skill commit"
        assert kwargs["completion_message"] == "Project X commit complete"


def test_claude_launch_uses_native_effort_and_resume_flags(monkeypatch):
    """Claude resume should materialize model and effort as native CLI flags."""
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
    monkeypatch.setenv("CLAUDE_MODEL", "sonnet-5[1m]")

    tracker.launch_agent("claude", "continue work", resume=True, reasoning_effort="high")

    assert commands == [[
        str(Path.home() / ".local/bin/claude"),
        "--dangerously-skip-permissions",
        "--model",
        "sonnet-5[1m]",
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
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "fetch_supergoal_research",
        lambda repo="": f"research for {repo}",
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False, reasoning_effort=None, **kwargs: launched.update(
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
    """A prompted -sg supergoal request should run the repo question prefix too.

    Parameters: monkeypatch - scoped environment and runtime hooks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    launched = {}
    fetch_calls = []

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "fetch_supergoal_research",
        lambda repo="": fetch_calls.append(repo) or f"research for {repo}",
    )
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, resume=False, reasoning_effort=None, **kwargs: launched.update(
            {"kind": kind, "prompt": prompt, "resume": resume, "reasoning_effort": reasoning_effort}
        )
        or 127,
    )

    result = tracker.cmd_launch_codex(tracker.parse_args(["ca", "-sg", "start", "editing"]))

    assert result == 127
    assert fetch_calls == [""]
    assert launched["prompt"].startswith("/goal start editing\n")
    assert "\nSearch results for `the default repository`:\nresearch for \n" in launched["prompt"]
    assert launched["reasoning_effort"] == "medium"
    print(None)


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


def _patch_qr_direct_launch(monkeypatch, tracker, state, launched):
    """Wire a no-slot-contention direct qwen launch for resume-picker tests."""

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


def test_qr_without_prompt_launches_cwd_resume_picker(monkeypatch):
    """No-argument qr should launch Qwen's cwd-scoped resume picker (no --all)."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    _patch_qr_direct_launch(monkeypatch, tracker, state, launched)

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert launched["kind"] == "qwen"
    assert launched["command"] == [
        tracker.AGENT_TYPES["qwen"]["command"],
        "--cd",
        "/repo",
        "resume",
    ]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qra_without_prompt_launches_resume_all_picker(monkeypatch):
    """No-argument qra should launch Qwen's all-repos resume picker (resume --all)."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    _patch_qr_direct_launch(monkeypatch, tracker, state, launched)

    result = tracker.cmd_resume_qwen(
        type("Args", (), {"prompt": [], "session_id": "", "resume_all": True})()
    )

    assert result == 127
    assert launched["command"] == [
        tracker.AGENT_TYPES["qwen"]["command"],
        "resume",
        "--all",
    ]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_prompt_direct_launch_marks_followup_chain(monkeypatch):
    """Prompted direct qr resumes should also show the next qwen follow-up prompt."""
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
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: f"enriched: {prompt}")
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"env": env, "command": command}),
    )

    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": ["continue"], "session_id": ""})())

    assert result == 127
    assert launched["command"] == [
        tracker.AGENT_TYPES["qwen"]["command"],
        "--cd",
        "/repo",
        "resume",
            "continue",
    ]
    assert launched["env"]["CODEX_AGENT_FOLLOWUP_CHAIN"] == "1"


def test_qr_direct_launch_preserves_prompt_with_native_skill_delivery(monkeypatch, tmp_path):
    """Keep Qwen resume text intact while preserving native skill selections.

    Parameters: monkeypatch - runtime patcher; tmp_path - isolated skill/settings files.
    Returns: None.
    """
    print(f'monkeypatch={monkeypatch}, tmp_path={tmp_path}')
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = {}
    prompts = tmp_path / "programming-prompts"
    source = prompts / "programming_prompt_rewritten_with_evals" / "prompts" / "programming-skills" / "logging" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text("---\nname: logging\n---\n# Logging\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text(
        '{"programming_prompts": {"skills": {"v2": {"logging": {"enabled": {"qa": true}}}}}}',
        encoding="utf-8",
    )

    @contextmanager
    def fake_locked_state():
        """Yield private tracker state.
        Parameters: none.
        Returns: the yielded mutable tracker state.
        """
        print('parameters=none')
        yield state
        print(None)

    monkeypatch.setattr(tracker, "SETTINGS_FILE", settings)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(prompts))
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "read_pending_tty_paste", lambda: "")
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *_args, **_kwargs: 1)
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(command=command),
    )

    before = settings.read_bytes()
    result = tracker.cmd_resume_qwen(
        type("Args", (), {"prompt": ["continue"], "session_id": ""})()
    )

    assert result == 127
    assert launched['command'][-1] == 'continue'
    assert settings.read_bytes() == before
    print(None)


def test_qr_without_prompt_queues_cwd_picker_when_slot_busy(monkeypatch):
    """No-argument qr should queue a cwd-scoped picker (resume_all False) when busy."""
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

    def fake_queue_qwen_turn(
        prompt, resume=False, session_id="", resume_all=False, no_skills=False
    ):
        """Capture the picker queue options without starting a worker."""
        queued.update(
            {
                "prompt": prompt,
                "resume": resume,
                "session_id": session_id,
                "resume_all": resume_all,
                "no_skills": no_skills,
            }
        )
        return 127

    monkeypatch.setattr(
        tracker,
        "queue_qwen_turn",
        fake_queue_qwen_turn,
    )

    result = tracker.cmd_resume_qwen(type("Args", (), {"prompt": [], "session_id": ""})())

    assert result == 127
    assert queued == {
        "prompt": "",
        "resume": True,
        "session_id": "",
        "resume_all": False,
        "no_skills": False,
    }


def test_all_repos_resume_commands_dispatch_and_default(monkeypatch):
    """cra/qra carry resume_all=True; clra/ccra route to the all-repos pickers."""
    tracker = load_tracker_module()

    cra = tracker.parse_args(["cra"])
    assert cra.func is tracker.cmd_resume_codex
    assert cra.resume_all is True

    qra = tracker.parse_args(["qra"])
    assert qra.func is tracker.cmd_resume_qwen
    assert qra.resume_all is True

    # The cwd-scoped variants must not carry resume_all.
    assert getattr(tracker.parse_args(["cr"]), "resume_all", False) is False
    assert getattr(tracker.parse_args(["qr"]), "resume_all", False) is False

    assert tracker.parse_args(["clra"]).func is tracker.cmd_resume_cline_all
    assert tracker.parse_args(["ccra"]).func is tracker.cmd_resume_claude_all


def test_codex_resume_all_appends_all_flag(monkeypatch):
    """cra with no prompt should hand launch_agent resume_all=True."""
    tracker = load_tracker_module()
    captured = {}

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "_supergoal_args", lambda args: ("", False))
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update({"kind": kind, "prompt": prompt, **kwargs}) or 127,
    )

    args = tracker.parse_args(["cra"])
    result = tracker.cmd_resume_codex(args)

    assert result == 127
    assert captured["kind"] == "codex"
    assert captured["prompt"] == ""
    assert captured["resume_all"] is True


def test_clr_repo_menu_resumes_selected_session(monkeypatch):
    """clr should present this repo's sessions and resume the chosen one by id."""
    tracker = load_tracker_module()
    captured = {}

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "repo")
    monkeypatch.setattr(
        tracker,
        "cline_project_sessions",
        lambda path: [
            {"sessionId": "sid-new", "prompt": "<user_input mode=\"act\">newest</user_input>", "updatedAt": "2026-06-30T10:00:00Z"},
            {"sessionId": "sid-old", "prompt": "older", "updatedAt": "2026-06-29T10:00:00Z"},
        ],
    )
    # Pick the second row (older session).
    monkeypatch.setattr(tracker, "pick_from_menu", lambda title, rows: rows[1][0])
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update({"kind": kind, **kwargs}) or 127,
    )

    args = tracker.parse_args(["clr"])
    result = tracker.cmd_resume_cline(args)

    assert result == 127
    assert captured["kind"] == "cline"
    assert captured["session_id"] == "sid-old"
    assert captured["resume"] is True


def test_clra_execs_native_cline_history(monkeypatch):
    """clra should exec Cline's native all-workspace history TUI."""
    tracker = load_tracker_module()
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield {}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *a, **k: {})
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update({"kind": kind, "command": command}),
    )

    result = tracker.cmd_resume_cline_all(tracker.parse_args(["clra"]))

    assert result == 127
    assert launched["kind"] == "cline"
    assert launched["command"] == [tracker.AGENT_TYPES["cline"]["command"], "history"]


def test_ccra_cross_project_picker_resumes_in_session_dir(monkeypatch):
    """ccra should launch `claude --resume <id>` from the chosen session's cwd."""
    tracker = load_tracker_module()
    launched = {}

    @contextmanager
    def fake_locked_state():
        """Provide a test double for locked state."""
        yield {}

    monkeypatch.setattr(tracker.sys, "stdin", _TtyStdin())
    monkeypatch.setattr(
        tracker,
        "claude_all_sessions",
        lambda: [{"session_id": "abc123", "cwd": "/repo/other", "label": "do a thing", "mtime": 0.0}],
    )
    monkeypatch.setattr(tracker, "pick_from_menu", lambda title, rows: rows[0][0])
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: cwd or "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "other")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *a, **k: {})
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.update(
            {"kind": kind, "project_path": project_path, "command": command}
        ),
    )

    result = tracker.cmd_resume_claude_all(tracker.parse_args(["ccra"]))

    assert result == 127
    assert launched["kind"] == "claude"
    assert launched["project_path"] == "/repo/other"
    assert launched["command"] == [tracker.AGENT_TYPES["claude"]["command"], "--resume", "abc123"]


def test_queued_qwen_turn_preserves_selector_model_env(monkeypatch):
    """Queued qa launches should receive the selector model from the enqueue env."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    @contextmanager
    def fake_locked_state():
        """Provide shared queue state for the enqueue and exec phases."""
        yield state

    def fake_exec(kind, project_path, env, command):
        """Capture the would-be exec payload without replacing the test process."""
        launched.append((kind, project_path, env, command))

    monkeypatch.setenv("CODEX_AGENT_LMSTUDIO_MODEL", "qwen3.8-27b")
    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda state, path, kind: 1)
    monkeypatch.setattr(tracker, "exec_agent_command", fake_exec)

    result = tracker.queue_qwen_turn("fix tests")

    assert result == 127
    assert launched
    assert launched[0][2]["CODEX_AGENT_LMSTUDIO_MODEL"] == "qwen3.8-27b"
    assert launched[0][2]["CODEX_AGENT_QUEUE_ID"].startswith("qa-")


def test_queued_qwen_resume_pins_default_project(monkeypatch):
    """A busy Qwen resume must keep the same explicit cwd as a direct qr."""
    tracker = load_tracker_module()
    state = {"agents": {}, "qwen_queue": [], "settings": {"qwen_parallelism": 1}}
    launched = []

    @contextmanager
    def fake_locked_state():
        """Provide shared queue state for enqueue and handoff."""
        yield state

    monkeypatch.setenv("AGENT_COMMAND_CENTER_QWEN_HANDOFF_DELAY", "0")
    monkeypatch.setattr(tracker, "resolve_resume_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(tracker, "clean_stale_agents", lambda state: None)
    monkeypatch.setattr(tracker, "scan_live_agents", lambda state: None)
    monkeypatch.setattr(tracker, "process_pending_qwen_interrupts", lambda state: None)
    monkeypatch.setattr(tracker, "clean_stale_queue_items", lambda state: None)
    monkeypatch.setattr(tracker, "mark_running_queue_done", lambda state: None)
    monkeypatch.setattr(tracker, "running_qwen_count", lambda state: 0)
    monkeypatch.setattr(
        tracker, "active_project_instance_number", lambda state, path, kind: 1
    )
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: launched.append(
            (project_path, command)
        ),
    )

    result = tracker.queue_qwen_turn("continue work", resume=True)

    assert result == 127
    assert launched == [
        (
            "/repo",
            [
                tracker.AGENT_TYPES["qwen"]["command"],
                "--cd",
                "/repo",
                "resume",
                "continue work",
            ],
        )
    ]


def test_default_model_for_kind_uses_pinned_codex_and_runtime_configs(monkeypatch, tmp_path):
    """Codex uses GPT-6.2 Sol by default while other providers read their configs.

    Parameters: monkeypatch - pytest monkeypatch fixture; tmp_path - isolated temporary directory.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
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
    monkeypatch.setenv("CLAUDE_MODEL", "sonnet-5[1m]")

    assert tracker.default_model_for_kind("codex") == "gpt-6.3-astra"
    assert tracker.default_model_for_kind("claude") == "sonnet-5[1m]"
    assert tracker.default_model_for_kind("qwen") == "qwen3-coder-30b"
    monkeypatch.delenv("CLAUDE_MODEL")
    assert tracker.default_model_for_kind("claude") == "haiku"
    print(None)


def test_claude_model_env_survives_tracked_launch_boundary(monkeypatch, tmp_path):
    """CLAUDE_MODEL becomes both a model flag and persistent tmux metadata."""

    tracker = load_tracker_module()
    captured: dict[str, object] = {}

    @contextmanager
    def fake_locked_state():
        """Provide empty tracker state for the launch."""

        yield {}

    monkeypatch.setenv("CLAUDE_MODEL", "sonnet-5[1m]")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker, "active_project_instance_number", lambda state, path, kind: 1
    )
    monkeypatch.setattr(tracker, "pxpipe_proxy_available", lambda: False)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, project_path, env, command: captured.update(
            kind=kind,
            project_path=project_path,
            env=env,
            command=command,
        ),
    )

    result = tracker.launch_agent("claude", "check environment")

    assert result == 127
    assert captured["kind"] == "claude"
    assert captured["project_path"] == "/repo"
    assert captured["env"]["CLAUDE_MODEL"] == "sonnet-5[1m]"
    assert captured["command"] == [
        tracker.AGENT_TYPES["claude"]["command"],
        "--dangerously-skip-permissions",
        "--model",
        "sonnet-5[1m]",
        "check environment",
    ]

def test_default_model_for_kind_reads_openrouter_and_nvidia_env(monkeypatch, tmp_path):
    """OpenRouter/NVIDIA/Grok default models come from documented env vars."""
    tracker = load_tracker_module()
    monkeypatch.setenv("OPENROUTER_CODEX_MODEL", "openai/gpt-6-astra")
    monkeypatch.setenv("NVIDIA_CODEX_MODEL", "deepseek-ai/deepseek-v4-pro")
    monkeypatch.setenv("GROK_CODEX_MODEL", "grok-4.6")
    assert tracker.default_model_for_kind("openrouter") == "openai/gpt-6-astra"
    assert tracker.default_model_for_kind("nvidia") == "deepseek-ai/deepseek-v4-pro"
    assert tracker.default_model_for_kind("grok") == "grok-4.6"
    # Clearing OpenRouter/NVIDIA falls back to empty; Grok keeps its shipped default.
    monkeypatch.delenv("OPENROUTER_CODEX_MODEL", raising=False)
    monkeypatch.delenv("NVIDIA_CODEX_MODEL", raising=False)
    monkeypatch.delenv("GROK_CODEX_MODEL", raising=False)
    assert tracker.default_model_for_kind("openrouter") == ""
    assert tracker.default_model_for_kind("nvidia") == ""
    assert tracker.default_model_for_kind("grok") == "grok-4.6"


def test_agent_metadata_env_keeps_dotted_model_version(monkeypatch, tmp_path):
    """Keep punctuation in the model label produced for a fresh launch.

    Parameters: monkeypatch - override launcher home; tmp_path - isolated runtime home.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch} tmp_path={tmp_path}")
    tracker = load_tracker_module()
    codex_home = tmp_path / "codex"
    codex_home.mkdir()
    (codex_home / "config.toml").write_text('model = "gpt-5.5"\n', encoding="utf-8")
    monkeypatch.setitem(tracker.AGENT_TYPES["codex"], "codex_home", str(codex_home))

    env = tracker.agent_metadata_env("codex", "/repo", "Example Project", 1)

    assert env["CODEX_AGENT_MODEL_NAME"] == "GPT 6.3 Astra"
    print(None)


def _write_lmstudio_selection(home, selected):
    """Persist a selected-model state file and a minimal profile catalog under HOME."""
    state_file = home / ".config" / "lm-studio" / "selected-model"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(selected + "\n", encoding="utf-8")
    catalog = home / ".config" / "lmstudio-local-agents" / "configs" / "lmstudio" / "model-profiles.json"
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(
        json.dumps({
            "profiles": [
                {"id": "qwen3.8-27b", "command": "qwen3.8-27b", "model_key": "qwen3.8-27b"},
            ]
        }),
        encoding="utf-8",
    )


def test_persisted_lmstudio_model_resolves_profile_id_to_model_key(monkeypatch, tmp_path):
    """A standalone `qwen3.8-27b` selection should resolve to its model key for later `qa`."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.Path, "home", classmethod(lambda cls: tmp_path))
    _write_lmstudio_selection(tmp_path, "qwen3.8-27b")

    assert tracker.persisted_lmstudio_model() == "qwen3.8-27b"


def test_persisted_lmstudio_model_missing_state_returns_empty(monkeypatch, tmp_path):
    """Without a persisted selection the resolver yields an empty string."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker.Path, "home", classmethod(lambda cls: tmp_path))

    assert tracker.persisted_lmstudio_model() == ""


# --- Workspace announcement -------------------------------------------------


def _capture_agent_tts(monkeypatch, tracker):
    """Patch the engine delegators to capture calls and report it as installed."""
    calls = []
    monkeypatch.setattr(tracker, "agent_tts_available", lambda: True)
    monkeypatch.setattr(
        tracker, "run_agent_tts", lambda args, **kwargs: calls.append(("run", args, kwargs)) or 0
    )
    monkeypatch.setattr(
        tracker, "spawn_agent_tts", lambda args: calls.append(("spawn", args, {}))
    )
    return calls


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


# ── Silent / speed / volume now delegate to the agent-tts engine ───────────────


def _silent_args(action=None, voice="af_sky", codex_home="/tmp"):
    """Build a Namespace for cmd_silent matching the registered subparser."""
    return argparse.Namespace(action=action, voice=voice, codex_home=codex_home)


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


def test_summarized_prompt_title_falls_back_when_kitty_absent(monkeypatch):
    """Use a neutral title when the kitty CLI is unavailable.

    Parameters: monkeypatch - isolated title service.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "external_kitty_description", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "normalize_task_description", lambda prompt: prompt)
    monkeypatch.setattr(
        tracker_project_context,
        "git_repo_root_name",
        lambda path: "agent_command_center",
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "agent_command_center-wt-title-proj-worktree",
    )
    assert tracker.summarized_prompt_title("fix the crash", "/repo") == (
        "Task - agent_command_center-wt-title-proj-worktree"
    )
    print(None)


def test_summarized_prompt_title_reuses_stored_session_label(monkeypatch):
    """The first prompt's label is reused for later prompts in the session."""
    tracker = load_tracker_module()
    monkeypatch.setattr(tracker, "normalize_task_description", lambda prompt: prompt)
    monkeypatch.setattr(
        tracker, "read_project_feature_label", lambda path, key: "first task label"
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_repo_root_name",
        lambda path: "agent_command_center",
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "agent_command_center-wt-title-proj-worktree",
    )
    def _must_not_call(*a, **k):
        """Fail the test if the external summarizer is invoked on reuse."""
        raise AssertionError("external_kitty_description must not be called on reuse")

    monkeypatch.setattr(tracker, "external_kitty_description", _must_not_call)
    title = tracker.summarized_prompt_title(
        "totally different follow-up prompt", "/repo", feature_key="session-1"
    )
    assert title == (
        "first task label - agent_command_center-wt-title-proj-worktree"
    )


def test_summarized_prompt_title_stores_label_on_first_prompt(monkeypatch):
    """With no stored label the external label is stored for session reuse."""
    tracker = load_tracker_module()
    stored: dict = {}
    monkeypatch.setattr(tracker, "normalize_task_description", lambda prompt: prompt)
    monkeypatch.setattr(tracker, "read_project_feature_label", lambda path, key: "")
    monkeypatch.setattr(
        tracker,
        "store_project_feature_label",
        lambda path, label, key=None: stored.update({"label": label, "key": key}),
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_repo_root_name",
        lambda path: "installation_scripts",
    )
    monkeypatch.setattr(
        tracker_project_context,
        "git_worktree_root_name",
        lambda path: "installation_scripts",
    )
    monkeypatch.setattr(
        tracker,
        "external_kitty_description",
        lambda task, path: {
            # Legacy external title format must NOT be used verbatim.
            "title": "first task label · Installation scripts",
            "status": tracker.STATUS_OK,
            "label": "first task label",
        },
    )
    title = tracker.summarized_prompt_title(
        "first prompt", "/repo", feature_key="session-1"
    )
    assert title == (
        "first task label - no worktree"
    )
    assert "·" not in title
    assert stored == {"label": "first task label", "key": "session-1"}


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
        "launch_env": {"CODEX_HOME": str(home), "CODEX_AGENT_FEATURE_KEY": "feature-a"},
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
        "launch_env": {"CODEX_HOME": str(tmp_path), "CODEX_AGENT_FEATURE_KEY": "fk"},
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
                       "CODEX_AGENT_FEATURE_KEY": "shortcut-key"},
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
                "launch_env": {"CODEX_HOME": str(home), "CODEX_AGENT_FEATURE_KEY": "fk"}}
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
                 "launch_env": {"CODEX_HOME": str(home), "CODEX_AGENT_FEATURE_KEY": "fk"}})
    tracker.recover_registered_session_turns(state, [path])
    assert agent["active_turn"] is True
    assert agent["active_turn_id"] == "new"
    assert tracker.parse_time(agent["active_started_at"]) == tracker.parse_time(started)
    assert sibling["active_turn_id"] == "sibling-turn"
    assert sibling["active_started_at"] == "keep"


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
