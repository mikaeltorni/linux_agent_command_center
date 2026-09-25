"""Tests for the Cline `cla` Agent Command Center launcher."""

from __future__ import annotations

import importlib.util
import sys
from contextlib import contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def load_tracker(name: str):
    """Load the extensionless tracker script as a Python module."""
    sys.path.insert(0, str(SCRIPTS))
    loader = SourceFileLoader(name, str(SCRIPTS / "codex-agent-tracker"))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_cla_parser_and_runtime_metadata(monkeypatch) -> None:
    """`cla` should select Cline and expose its native model/thinking flags."""
    tracker = load_tracker("acc_cline_parser_test")
    args = tracker.parse_args(["cla", "-h", "--model", "cline/model", "fix it"])

    assert args.reasoning_effort == "high"
    assert args.model == "cline/model"
    assert args.prompt == ["fix it"]
    assert tracker.AGENT_TYPES["cline"]["display"] == "Cline Agent"
    assert tracker.voice_label(kind="cline") == "cline"
    monkeypatch.setenv("CLINE_TTS_VOICE", "af_cline")
    assert tracker.voice_for_kind("cline", {}) == "af_cline"
    assert tracker.codex_home_for_kind("cline", {}) == str(Path.home() / ".cline")

    resume = tracker.parse_args(["clr", "--id", "session-123", "continue"])
    assert resume.session_id == "session-123"
    assert resume.prompt == ["continue"]

    commit = tracker.parse_args(["clac"])
    assert commit.commit_mode is True
    assert commit.reasoning_effort == "medium"


def test_cla_launch_forwards_native_cline_arguments(monkeypatch) -> None:
    """ACC should execute Cline with --model/--thinking and the prompt."""
    tracker = load_tracker("acc_cline_launch_test")
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty tracker state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, command)),
    )

    tracker.launch_agent(
        "cline", "fix it", reasoning_effort="high", model="cline/model"
    )

    assert commands == [
        (
            "cline",
            [
                tracker.AGENT_TYPES["cline"]["command"],
                "--model",
                "cline/model",
                "--thinking",
                "high",
                "fix it",
            ],
        )
    ]


def test_cline_positional_prompt_pads_single_word_prompts() -> None:
    """A whitespace-less prompt gains a trailing space; others are untouched."""
    tracker = load_tracker("acc_cline_positional_prompt_test")

    assert tracker.cline_positional_prompt("hi") == "hi "
    assert tracker.cline_positional_prompt("fix it") == "fix it"
    assert tracker.cline_positional_prompt("line1\nline2") == "line1\nline2"
    assert tracker.cline_positional_prompt("") == ""


def test_cla_launch_accepts_single_word_prompt(monkeypatch) -> None:
    """`cla hi` must reach Cline as a whitespace-padded, accepted positional.

    Cline rejects a lone bare token (``Unknown command or unquoted prompt``), so
    ACC pads single-word prompts to keep `cla <word>` working from any directory.
    """
    tracker = load_tracker("acc_cline_single_word_test")
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty tracker state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, command)),
    )

    tracker.launch_agent("cline", "hi")

    assert commands == [
        ("cline", [tracker.AGENT_TYPES["cline"]["command"], "hi "])
    ]


def test_launch_agent_interactive_cline_requests_tui_unpadded(monkeypatch) -> None:
    """Interactive Cline launches pass ``-i`` and forward the raw prompt.

    Cline's TUI auto-submits a non-empty initialPrompt and stays open, and
    ``-i`` requests interactive TUI mode, so no whitespace padding is needed.
    """
    tracker = load_tracker("acc_cline_interactive_launch_test")
    commands = []

    @contextmanager
    def fake_locked_state():
        """Provide empty tracker state for launch command construction."""
        yield {"agents": {}}

    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "human_project_name", lambda path: "Repo")
    monkeypatch.setattr(tracker, "active_project_instance_number", lambda *args: 1)
    monkeypatch.setattr(tracker, "agent_metadata_env", lambda *args: {})
    monkeypatch.setattr(tracker, "locked_state", fake_locked_state)
    monkeypatch.setattr(
        tracker,
        "exec_agent_command",
        lambda kind, path, env, command: commands.append((kind, command)),
    )

    tracker.launch_agent("cline", "hi", interactive=True)

    assert commands == [
        ("cline", [tracker.AGENT_TYPES["cline"]["command"], "-i", "hi"])
    ]


def test_cla_launch_requests_interactive_tui(monkeypatch) -> None:
    """`cla` must open the interactive TUI seeded with the raw prompt."""
    tracker = load_tracker("acc_cla_interactive_test")
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    assert tracker.cmd_launch_cline(tracker.parse_args(["cla", "hi"])) == 0
    assert launched[0][0] == "cline"
    assert launched[0][1] == "hi"
    assert launched[0][2]["interactive"] is True


def test_clac_commit_stays_one_shot(monkeypatch) -> None:
    """`clac` must NOT open the TUI so the commit task runs to completion."""
    tracker = load_tracker("acc_clac_one_shot_test")
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    assert tracker.cmd_launch_cline(tracker.parse_args(["clac"])) == 0
    assert launched[0][0] == "cline"
    assert launched[0][2]["interactive"] is False


def test_installer_generates_cla_helper() -> None:
    """Clean installs must put launch/resume/commit Cline helpers on PATH."""
    helper = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "acc_front_ends=(ca cx cap cca cla qa ga oa na" in helper
    assert "ca|cx|cap|cca|cla|qa|ga|oa|na|oca)" in helper
    # clr is no longer prompted; it opens its repo history menu instantly.
    assert "cr|ccr|nr|ocr)" in helper
    assert "cr|ccr|gr)" not in helper
    assert "cr|ccr|clr)" not in helper
    assert "cra ccra clra qra" in helper
    assert "clac" in helper


def test_cline_resume_uses_latest_project_session(monkeypatch) -> None:
    """`clr` should translate to Cline's documented --id resume option."""
    tracker = load_tracker("acc_cline_resume_test")
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "latest_cline_session_id", lambda path: "session-123")
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    args = tracker.parse_args(["clr", "continue"])
    assert tracker.cmd_resume_cline(args) == 0
    assert launched == [
        (
            "cline",
                tracker.inject_programming_instructions("continue", "/repo", kind="cline"),
            {
                "resume": True,
                "reasoning_effort": "medium",
                "model": None,
                "session_id": "session-123",
                "no_skills": False,
            },
        )
    ]


def test_cline_commit_alias_applies_commit_instruction(monkeypatch) -> None:
    """`clac` should execute a commit task even with no additional prompt."""
    tracker = load_tracker("acc_cline_commit_test")
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    assert tracker.cmd_launch_cline(tracker.parse_args(["clac"])) == 0
    assert launched[0][0] == "cline"
    assert "commit-guidelines skill" in launched[0][1]
    assert launched[0][2]["completion_message"].endswith("commit complete")


def test_cline_clean_env_strips_hub_vars(monkeypatch) -> None:
    """cline_clean_env removes hub-daemon vars while preserving the rest."""
    tracker = load_tracker("acc_cline_clean_env_test")
    monkeypatch.setenv("CLINE_RUN_AS_HUB_DAEMON", "1")
    monkeypatch.setenv("CLINE_NO_INTERACTIVE", "1")
    monkeypatch.setenv("KEEP_ME", "yes")

    env = tracker.cline_clean_env()

    assert "CLINE_RUN_AS_HUB_DAEMON" not in env
    assert "CLINE_NO_INTERACTIVE" not in env
    assert env.get("KEEP_ME") == "yes"


def test_exec_agent_command_strips_cline_hub_env(monkeypatch) -> None:
    """A cline launch must not inherit CLINE_RUN_AS_HUB_DAEMON from the parent."""
    tracker = load_tracker("acc_cline_exec_env_test")
    captured: dict = {}

    class Result:
        """Successful Cline child result for the tracked launcher."""

        returncode = 0

    def fake_run(command: list[str], **kwargs) -> Result:
        """Capture the merged environment instead of launching Cline."""
        captured["env"] = kwargs["env"]
        return Result()

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    monkeypatch.setattr(tracker, "cmd_start", lambda args: 0)
    monkeypatch.setattr(tracker, "cmd_finish", lambda args: 0)
    monkeypatch.setattr(tracker.os, "chdir", lambda path: None)
    # The launcher refuses to start outside a git checkout; this test covers the
    # environment merge, so accept the synthetic project path as a repo root.
    monkeypatch.setattr(tracker, "is_git_project_root", lambda path: True)
    monkeypatch.setenv("CLINE_RUN_AS_HUB_DAEMON", "1")
    monkeypatch.setenv("CLINE_NO_INTERACTIVE", "1")

    try:
        tracker.exec_agent_command("cline", "/repo", {"FOO": "bar"}, ["cline", "prompt"])
    except SystemExit as exc:
        assert exc.code == 0

    assert "CLINE_RUN_AS_HUB_DAEMON" not in captured["env"]
    assert "CLINE_NO_INTERACTIVE" not in captured["env"]
    assert captured["env"].get("FOO") == "bar"


def test_exec_agent_command_preserves_env_for_non_cline(monkeypatch) -> None:
    """Non-cline launches must keep inherited CLINE_* vars untouched."""
    tracker = load_tracker("acc_non_cline_exec_env_test")
    captured: dict = {}

    def fake_execvpe(file: str, args: list[str], env: dict[str, str]) -> None:
        """Capture the merged environment instead of replacing the process."""
        captured["env"] = env

    monkeypatch.setattr(tracker.os, "execvpe", fake_execvpe)
    monkeypatch.setattr(tracker.os, "chdir", lambda path: None)
    # See above: the git-root guard is not what this test exercises.
    monkeypatch.setattr(tracker, "is_git_project_root", lambda path: True)
    monkeypatch.setenv("CLINE_RUN_AS_HUB_DAEMON", "1")

    tracker.exec_agent_command("codex", "/repo", {}, ["codex", "prompt"])

    assert captured["env"].get("CLINE_RUN_AS_HUB_DAEMON") == "1"


def test_latest_cline_session_id_strips_hub_env(monkeypatch) -> None:
    """clr's history lookup must pass a hub-daemon-free environment."""
    tracker = load_tracker("acc_cline_history_env_test")
    captured: dict = {}

    class FakeResult:
        returncode = 0
        stdout = "[]"

    def fake_run(cmd: list[str], **kwargs: object) -> FakeResult:
        """Capture the environment passed to the subprocess."""
        captured["env"] = kwargs.get("env")
        return FakeResult()

    monkeypatch.setattr(tracker.subprocess, "run", fake_run)
    monkeypatch.setenv("CLINE_RUN_AS_HUB_DAEMON", "1")

    tracker.latest_cline_session_id("/repo")

    assert "CLINE_RUN_AS_HUB_DAEMON" not in (captured["env"] or {})
