"""test_agent_tracker_runtime checks: parsers scenarios (split from tests/test_agent_tracker_runtime.py)."""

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
