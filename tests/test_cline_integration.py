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


def test_installer_generates_cla_helper() -> None:
    """Clean installs must put launch/resume/commit Cline helpers on PATH."""
    helper = (ROOT / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "for command_name in ca cca cla qa cr ccr clr" in helper
    assert "ca|cca|cla|qa)" in helper
    assert "cr|ccr|clr)" in helper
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
            tracker.inject_programming_instructions("continue", "/repo"),
            {
                "resume": True,
                "reasoning_effort": "medium",
                "model": None,
                "session_id": "session-123",
            },
        )
    ]


def test_cline_commit_alias_applies_commit_instruction(monkeypatch) -> None:
    """`clac` should execute a commit task even with no additional prompt."""
    tracker = load_tracker("acc_cline_commit_test")
    launched = []
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *args, **kwargs: None)
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: launched.append((kind, prompt, kwargs)) or 0,
    )

    assert tracker.cmd_launch_cline(tracker.parse_args(["clac"])) == 0
    assert launched[0][0] == "cline"
    assert "commit-guidelines skill" in launched[0][1]
    assert launched[0][2]["completion_message"].endswith("commit complete")
