"""Contracts for the NVIDIA ``na`` dispatcher front-end.

``na`` is standardized on ``ca``/``qa``: it is a thin front-end that routes
through the agent-command-center dispatcher, which joins multi-word prompts,
applies the default ``/goal`` prefix, honors ``-l/-m/-h`` reasoning selection,
and execs the isolated tracked launcher. These tests lock that routing so the
old standalone-wrapper regressions (``na test test`` -> "unrecognized
subcommand", no default goal, dead ``-l/-m/-h``) cannot come back.
"""

from pathlib import Path
import importlib.util


ROOT = Path(__file__).resolve().parents[1]


def load_tracker():
    """Load the extensionless tracker script as a Python module."""
    path = ROOT / "scripts/codex-agent-tracker"
    spec = importlib.util.spec_from_file_location("nvidia_dispatch_tracker", path)
    if spec is None or spec.loader is None:
        from importlib.machinery import SourceFileLoader

        spec = importlib.util.spec_from_loader(
            "nvidia_dispatch_tracker",
            SourceFileLoader("nvidia_dispatch_tracker", str(path)),
        )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stub_launch(tracker, monkeypatch, captured):
    """Neutralize side effects and capture the resulting launch call."""
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *a, **k: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *a, **k: "title")
    monkeypatch.setattr(tracker, "inject_programming_instructions", lambda prompt, path, **kwargs: prompt)
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt, **kwargs) or 0,
    )


def test_oa_routes_to_codex_family_launch_with_nvidia_kind() -> None:
    """``na`` reuses the shared codex launch handler with the nvidia kind."""
    tracker = load_tracker()
    args = tracker.parse_args(["na", "hello"])
    assert args.func is tracker.cmd_launch_codex
    assert args.kind == "nvidia"


def test_oa_joins_multi_word_prompt(monkeypatch) -> None:
    """``na test test`` must become a single prompt, not a codex subcommand."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured = {}
    _stub_launch(tracker, monkeypatch, captured)

    result = tracker.cmd_launch_codex(tracker.parse_args(["na", "test", "test"]))

    assert result == 0
    assert captured["kind"] == "nvidia"
    assert captured["prompt"] == "test test"


def test_oa_applies_default_goal_without_flag(monkeypatch) -> None:
    """With goal-default on, a bare ``na`` prompt is prefixed with ``/goal``."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: True)
    captured = {}
    _stub_launch(tracker, monkeypatch, captured)

    tracker.cmd_launch_codex(tracker.parse_args(["na", "fix", "the", "bug"]))

    assert captured["prompt"] == "/goal fix the bug"


def test_oa_reasoning_effort_flags(monkeypatch) -> None:
    """``-l/-m/-h/-xh`` select the reasoning effort forwarded to the launcher."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    for flag, effort in (
        ("-l", "low"),
        ("-m", "medium"),
        ("-h", "high"),
        ("-xh", "xhigh"),
        ("-max", "max"),
        ("-ultra", "ultra"),
    ):
        captured = {}
        _stub_launch(tracker, monkeypatch, captured)
        tracker.cmd_launch_codex(tracker.parse_args(["na", flag, "do", "it"]))
        assert captured["reasoning_effort"] == effort, flag
        assert captured["prompt"] == "do it"


def test_oa_default_reasoning_effort_is_high() -> None:
    """Without a flag, ``na`` defaults to the NVIDIA config effort (high)."""
    tracker = load_tracker()
    args = tracker.parse_args(["na", "hello"])
    assert args.reasoning_effort == "high"


def test_oa_ls_is_a_normal_prompt_not_a_model_list(monkeypatch) -> None:
    """NVIDIA is single-model, so ``na ls`` launches with prompt ``ls``."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "goal_default_enabled", lambda: False)
    captured = {}
    _stub_launch(tracker, monkeypatch, captured)

    result = tracker.cmd_launch_codex(tracker.parse_args(["na", "ls"]))

    assert result == 0
    assert captured["kind"] == "nvidia"
    assert captured["prompt"] == "ls"


def test_model_specs_is_graceful_for_single_model_runtimes() -> None:
    """A runtime without a flag catalog yields an empty spec list, never KeyError."""
    tracker = load_tracker()
    assert tracker.model_specs("nvidia") == ()


def test_nvidia_kind_execs_launcher_not_front_end() -> None:
    """The nvidia kind must exec the tracked launcher, never the ``na`` front-end."""
    tracker = load_tracker()
    command = tracker.AGENT_TYPES["nvidia"]["command"]
    assert command.endswith("/.local/bin/nvidia")
    assert not command.endswith("/na")


def test_oa_front_end_is_a_dispatcher_command() -> None:
    """``na`` ships as a dispatcher front-end and interactive prompt command."""
    installer = (ROOT / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    # Registered in the shared thin-wrapper command loop...
    assert " na " in installer
    # ...and prompts for input when run bare, exactly like ca/qa.
    assert "ca|cx|cap|cca|cla|qa|ga|oa|na|oca)" in installer


def test_launcher_is_installed_under_launcher_command() -> None:
    """The NVIDIA tracked launcher installs under its own command, not ``na``."""
    defaults = (ROOT / "configs/lmstudio/defaults.sh").read_text(encoding="utf-8")
    lib = (ROOT / "lib/nvidia_codex.sh").read_text(encoding="utf-8")
    assert 'NVIDIA_CODEX_LAUNCHER_COMMAND="nvidia"' in defaults
    assert 'bin/$NVIDIA_CODEX_LAUNCHER_COMMAND' in lib


def test_nr_routes_to_resume_with_nvidia_kind() -> None:
    """``nr`` reuses the shared codex resume handler with the nvidia kind."""
    tracker = load_tracker()
    args = tracker.parse_args(["nr"])
    assert args.func is tracker.cmd_resume_codex
    assert args.kind == "nvidia"


def test_nr_resume_targets_nvidia_launcher(monkeypatch) -> None:
    """A bare ``nr`` on a TTY resumes the nvidia runtime via its own launcher."""
    tracker = load_tracker()
    monkeypatch.setattr(tracker, "resolve_project_root", lambda cwd=None: "/repo")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    captured = {}
    monkeypatch.setattr(
        tracker,
        "launch_agent",
        lambda kind, prompt, **kwargs: captured.update(kind=kind, prompt=prompt, resume=kwargs.get("resume")) or 0,
    )
    result = tracker.cmd_resume_codex(tracker.parse_args(["nr"]))
    assert result == 0
    assert captured["kind"] == "nvidia"
    assert captured["resume"] is True
