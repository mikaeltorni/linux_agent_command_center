"""test_agent_tracker_runtime checks: titles scenarios (split from tests/test_agent_tracker_runtime.py)."""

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
