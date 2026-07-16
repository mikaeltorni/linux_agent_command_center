"""Harness-native general-programming-guidelines injection contract tests."""

from __future__ import annotations

import argparse
import os
import tempfile
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4

import pytest


ROOT_DIR = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT_DIR / "scripts" / "agent_command_center_activation.py"
GUIDELINES_VERSION = "1.8.3"


@contextmanager
def temporary_env(**updates: str):
    """Temporarily set environment variables for one test."""
    previous = {name: os.environ.get(name) for name in updates}
    try:
        for name, value in updates.items():
            os.environ[name] = value
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def load_activation_module():
    """Import the activation helper module under a unique test name."""
    spec = spec_from_file_location(f"harness_injection_{uuid4().hex}", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to create import spec for activation module")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_canonical_skill(shared: Path) -> None:
    skill = shared / "skills" / "general-programming-guidelines" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: general-programming-guidelines\n"
        f"description: v{GUIDELINES_VERSION} — Mandatory engineering workflow\n---\n"
        "## Work Loop\nCreate the isolated worktree first.\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    ("kind", "invocation_token"),
    [
        ("codex", "$general-programming-guidelines"),
        ("api", "$general-programming-guidelines"),
        ("qwen", "$general-programming-guidelines"),
        ("openrouter", "$general-programming-guidelines"),
        ("nvidia", "$general-programming-guidelines"),
        ("claude", "/general-programming-guidelines"),
        ("cline", "/general-programming-guidelines"),
        ("grok", "/general-programming-guidelines"),
    ],
)
def test_inject_programming_instructions_uses_kind_native_invocation(kind, invocation_token):
    """Each ACC runtime kind receives its documented skill invocation form."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        shared = root / "programming_prompts"
        project.mkdir()
        _write_canonical_skill(shared)
        module = load_activation_module()

        with temporary_env(PROGRAMMING_PROMPTS_DIR=str(shared)):
            enriched = module.inject_programming_instructions(
                "user task",
                str(project),
                kind=kind,
            )

        directive = (
            f"Read the instructions: {invocation_token} v{GUIDELINES_VERSION} — "
            "they are mandatory for this task."
        )
        assert enriched == f"user task\n\n{directive}"
        assert invocation_token in enriched
        assert f"v{GUIDELINES_VERSION}" in enriched


def test_inject_programming_instructions_opencode_uses_skill_tool_directive():
    """OpenCode prompts name the skill and tell the agent to load it via the skill tool."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        shared = root / "programming_prompts"
        project.mkdir()
        _write_canonical_skill(shared)
        module = load_activation_module()

        with temporary_env(PROGRAMMING_PROMPTS_DIR=str(shared)):
            enriched = module.inject_programming_instructions(
                "user task",
                str(project),
                kind="opencode",
            )

        directive = (
            f"Read the instructions: load general-programming-guidelines "
            f"v{GUIDELINES_VERSION} with the skill tool — they are mandatory for this task."
        )
        assert enriched == f"user task\n\n{directive}"
        assert "$general-programming-guidelines" not in enriched
        assert "/general-programming-guidelines" not in enriched


def test_programming_skill_directive_map_covers_all_programming_skill_kinds():
    """The kind map must cover every runtime that receives injection."""
    module = load_activation_module()

    assert module.PROGRAMMING_SKILL_KINDS == {
        "codex",
        "api",
        "qwen",
        "openrouter",
        "nvidia",
        "claude",
        "cline",
        "grok",
        "opencode",
    }
    for kind in sorted(module.PROGRAMMING_SKILL_KINDS):
        directive = module.programming_skill_directive(kind, GUIDELINES_VERSION)
        assert "general-programming-guidelines" in directive
        assert f"v{GUIDELINES_VERSION}" in directive


def _load_tracker_module():
    import importlib.util
    import sys
    from importlib.machinery import SourceFileLoader

    tracker_path = ROOT_DIR / "scripts" / "codex-agent-tracker"
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    loader = SourceFileLoader("codex_agent_tracker_harness_test", str(tracker_path))
    spec = importlib.util.spec_from_loader("codex_agent_tracker_harness_test", loader)
    assert spec is not None and spec.loader is not None
    tracker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tracker)
    return tracker


def test_tracker_inject_programming_instructions_forwards_kind(monkeypatch, tmp_path):
    """The tracker wrapper must pass the launch kind into the activation helper."""
    tracker = _load_tracker_module()
    captured: list[str] = []

    def _capture(prompt, project_path, *, kind="codex", append_log=None, **kwargs):
        captured.append(kind)
        return f"{prompt}\n\nkind={kind}"

    monkeypatch.setattr(tracker, "_inject_programming_instructions", _capture)

    assert tracker.inject_programming_instructions("task", str(tmp_path), kind="claude").endswith(
        "kind=claude"
    )
    assert tracker.inject_programming_instructions("task", str(tmp_path), kind="grok").endswith(
        "kind=grok"
    )
    assert captured == ["claude", "grok"]


@pytest.mark.parametrize(
    ("command", "kind", "invocation_token"),
    [
        ("cca", "claude", "/general-programming-guidelines"),
        ("cla", "cline", "/general-programming-guidelines"),
        ("ga", "grok", "/general-programming-guidelines"),
        ("ca", "codex", "$general-programming-guidelines"),
        ("oa", "openrouter", "$general-programming-guidelines"),
    ],
)
def test_launch_commands_inject_kind_native_guidelines(
    monkeypatch,
    tmp_path,
    command,
    kind,
    invocation_token,
):
    """Launch handlers must pass harness-correct guidelines into launch_agent."""
    tracker = _load_tracker_module()
    shared = tmp_path / "programming_prompts"
    _write_canonical_skill(shared)
    monkeypatch.setenv("PROGRAMMING_PROMPTS_DIR", str(shared))
    monkeypatch.chdir(tmp_path)

    captured: dict[str, str] = {}

    def _launch_agent(launch_kind, prompt, **kwargs):
        captured["kind"] = launch_kind
        captured["prompt"] = prompt
        return 0

    monkeypatch.setattr(tracker, "launch_agent", _launch_agent)
    monkeypatch.setattr(tracker, "set_terminal_prompt_title", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        tracker,
        "summarized_prompt_title",
        lambda *_args, **_kwargs: "title",
    )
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
    assert invocation_token in captured["prompt"]
    assert f"v{GUIDELINES_VERSION}" in captured["prompt"]