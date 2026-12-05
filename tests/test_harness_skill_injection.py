"""Cross-harness tests proving ACC no longer injects programming skill commands."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT_DIR = Path(__file__).resolve().parent.parent
TRACKER_PATH = ROOT_DIR / "scripts" / "codex-agent-tracker"


def _load_tracker_module():
    """Load the executable tracker as a test module."""
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_harness_test", str(TRACKER_PATH))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_harness_test", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    return tracker


@pytest.mark.parametrize("kind", ["codex", "qwen", "openrouter", "nvidia", "claude", "cline", "grok", "opencode"])
def test_legacy_activation_helper_is_noop(kind, tmp_path):
    """The compatibility helper never emits a harness-native skill command."""
    from agent_command_center_activation import inject_programming_instructions

    prompt = inject_programming_instructions("user task", str(tmp_path), kind=kind)

    assert prompt == "user task"
    assert "general-programming-guidelines" not in prompt


@pytest.mark.parametrize(
    ("command", "kind"),
    [("cca", "claude"), ("cla", "cline"), ("ga", "grok"), ("ca", "codex"), ("oa", "openrouter")],
)
def test_launch_commands_forward_only_user_prompt(monkeypatch, tmp_path, command, kind):
    """Every shared launch path sends no automatic programming-skill directive."""
    tracker = _load_tracker_module()
    monkeypatch.chdir(tmp_path)

    captured: dict[str, str] = {}

    def _launch_agent(launch_kind, prompt, **kwargs):
        captured["kind"] = launch_kind
        captured["prompt"] = prompt
        return 0

    monkeypatch.setattr(tracker, "launch_agent", _launch_agent)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(tracker, "summarized_prompt_title", lambda *_args, **_kwargs: "title")
    monkeypatch.setattr(tracker, "resolve_project_root", lambda *_args, **_kwargs: str(tmp_path))
    monkeypatch.setattr(tracker, "should_prefix_goal", lambda *_args, **_kwargs: False)

    namespace = {
        "prompt": ["fix", "tests"],
        "command": command,
        "commit_mode": False,
        "reasoning_effort": None,
        "model": None,
        "recursive": False,
    }
    if command in {"oa", "na"}:
        namespace["kind"] = kind
    args = argparse.Namespace(**namespace)
    if command == "cca":
        exit_code = tracker.cmd_launch_claude(args)
    elif command == "cla":
        exit_code = tracker.cmd_launch_cline(args)
    elif command == "ga":
        exit_code = tracker.cmd_launch_grok(args)
    else:
        exit_code = tracker.cmd_launch_codex(args)

    assert exit_code == 0
    assert captured["kind"] == kind
    assert captured["prompt"] == "fix tests"
    assert "general-programming-guidelines" not in captured["prompt"]


def test_rate_limit_probe_skips_skill_flags_and_prompt_annotations(monkeypatch):
    """Synthetic probe launches suppress host instructions and leave the prompt intact.

    Parameters: monkeypatch - scoped environment and runtime hooks.
    Returns: None.
    """
    print(f"monkeypatch={monkeypatch}")
    tracker = _load_tracker_module()
    monkeypatch.setenv(tracker.RATE_LIMIT_PROBE_ENV, "1")
    monkeypatch.setattr(
        tracker,
        "codex_skill_config_override",
        lambda *_args, **_kwargs: '-c skills="unexpected"',
    )

    args = tracker.programming_prompt_launch_args("codex")
    options = list(zip(args, args[1:]))
    assert ("-c", "project_doc_max_bytes=0") in options
    assert ("-c", "skills.include_instructions=false") in options
    assert ("--enable", "skip_host_skill_discovery") in options
    assert 'skills="unexpected"' not in " ".join(args)
    assert tracker.annotate_agent_prompt("codex", "ping") == "ping"
    print(None)
