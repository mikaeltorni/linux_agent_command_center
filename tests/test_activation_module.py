#!/usr/bin/env python3
"""Tests for Agent Command Center programming-instruction helpers.

Components:
  - load_activation_module(): Imports the standalone activation helper module.
  - test_configured_fallback_programming_instructions(): Verifies project-local
    files fall back to shared command-center configuration.

Usage:
  python3 tests/test_activation_module.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4


ROOT_DIR = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT_DIR / "scripts" / "agent_command_center_activation.py"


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
    spec = spec_from_file_location(f"activation_test_{uuid4().hex}", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to create import spec for activation module")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_test_skill(shared: Path, version: str = "1.8.3") -> None:
    skill = shared / "skills" / "general-programming-guidelines" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: general-programming-guidelines\n"
        f"description: v{version} — Mandatory engineering workflow\n---\n"
        "## Work Loop\nCreate the isolated worktree first.\n"
        + ("long skill body detail\n" * 2000),
        encoding="utf-8",
    )


def test_inject_programming_instructions_adds_short_skill_reference_after_prompt():
    """The user task stays first and the explicit skill marker stays short."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        shared = root / "programming_prompts"
        project.mkdir()
        _write_test_skill(shared, version="1.7")
        module = load_activation_module()
        messages = []
        with temporary_env(PROGRAMMING_PROMPTS_DIR=str(shared)):
            enriched = module.inject_programming_instructions(
                "prompt", str(project), append_log=messages.append
            )

        expected = (
            "prompt\n\nRead the instructions: $general-programming-guidelines "
            "v1.7 — they are mandatory for this task."
        )
        assert enriched == expected
        assert len(enriched) < 256
        assert "long skill body detail" not in enriched
        assert any("v1.7" in message for message in messages)

        with temporary_env(PROGRAMMING_PROMPTS_DIR=str(shared)):
            repeated = module.inject_programming_instructions(
                enriched, str(project), append_log=messages.append
            )
        assert repeated == enriched


def test_inject_programming_instructions_rejects_unknown_kind(tmp_path):
    """Unknown kinds fail closed instead of receiving invalid syntax."""
    shared = tmp_path / "programming_prompts"
    _write_test_skill(shared, version="1.8.1")
    module = load_activation_module()

    with temporary_env(PROGRAMMING_PROMPTS_DIR=str(shared)):
        try:
            module.inject_programming_instructions("prompt", str(tmp_path), kind="other")
        except ValueError as exc:
            assert "unsupported skill invocation kind" in str(exc)
        else:
            raise AssertionError("unknown kind should fail closed")


def test_activation_module_imports_from_installed_bin_layout(tmp_path):
    """Copied runtime modules should import from one flat installed bin dir."""
    runtime_bin = tmp_path / "bin"
    runtime_bin.mkdir()
    shutil.copy2(MODULE_PATH, runtime_bin / "agent_command_center_activation.py")
    shutil.copy2(ROOT_DIR / "scripts" / "acc_logging_utils.py", runtime_bin / "acc_logging_utils.py")

    probe = (
        "from pathlib import Path\n"
        "import agent_command_center_activation as activation\n"
        "value = activation.tracker_config_value(\n"
        "    'ACC_TEST_MISSING', environ={}, tracker_env_file=Path('missing.env')\n"
        ")\n"
        "assert value == ''\n"
    )
    env = {**os.environ, "PYTHONPATH": str(runtime_bin)}
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_plugin_synchronization_is_not_part_of_acc_runtime():
    """Plugin source and cache updates belong to the standalone setup repo."""
    module = load_activation_module()

    assert not hasattr(module, "sync_programming_plugin")
    assert not hasattr(module, "PROGRAMMING_SKILL_HEADER")


def test_agents_merge_automation_is_removed():
    """The runtime must not expose or ship AGENTS.md merge automation."""
    module = load_activation_module()

    assert not hasattr(module, "activate_agent_instructions")
    assert not hasattr(module, "resolve_activation_script")
    assert not (ROOT_DIR / "scripts" / "activate_agent_instructions.sh").exists()


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_") and callable(t)]
    failed = 0
    for test_fn in tests:
        try:
            test_fn()
            print(f"  PASS: {test_fn.__doc__}")
        except Exception as exc:
            failed += 1
            print(f"  FAIL: {test_fn.__doc__} - {exc}")
    raise SystemExit(failed)