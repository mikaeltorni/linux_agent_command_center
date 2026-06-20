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


def test_inject_programming_instructions_is_noop():
    """Prompts are returned unchanged; agents read AGENTS.md automatically."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        shared = root / "shared"
        project.mkdir()
        shared.mkdir()
        programming_md = shared / "programming.md"
        programming_md.write_text("## THE MAIN AGENTIC WORK LOOP\nshared instructions\n", encoding="utf-8")
        module = load_activation_module()
        with temporary_env(AGENT_COMMAND_CENTER_PROGRAMMING_MD=str(programming_md)):
            enriched = module.inject_programming_instructions("prompt", str(project), append_log=lambda _msg: None)

        assert enriched == "prompt", enriched
        assert "shared instructions" not in enriched, enriched


def test_activation_module_imports_from_installed_bin_layout(tmp_path):
    """Copied runtime modules should import from one flat installed bin dir."""
    runtime_bin = tmp_path / "bin"
    runtime_bin.mkdir()
    shutil.copy2(MODULE_PATH, runtime_bin / "agent_command_center_activation.py")
    shutil.copy2(ROOT_DIR / "scripts" / "logging_utils.py", runtime_bin / "logging_utils.py")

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


def test_sync_programming_plugin_updates_codex_instruction_files():
    """Shared programming instructions should refresh the Codex plugin skill."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        programming_md = root / "programming.md"
        plugin_skill = root / "plugin" / "skills" / "programming-guidelines" / "SKILL.md"
        programming_md.write_text("# Canonical rules\n\nUse tests first.\n", encoding="utf-8")

        module = load_activation_module()
        changed = module.sync_programming_plugin(
            programming_md,
            plugin_skill=plugin_skill,
        )

        assert changed == [plugin_skill]
        assert "name: programming-guidelines" in plugin_skill.read_text(encoding="utf-8")
        assert "Use tests first." in plugin_skill.read_text(encoding="utf-8")


def test_sync_programming_plugin_is_idempotent():
    """Unchanged programming instructions should not rewrite synchronized files."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        programming_md = root / "programming.md"
        plugin_skill = root / "plugin" / "skills" / "programming-guidelines" / "SKILL.md"
        programming_md.write_text("# Canonical rules\n", encoding="utf-8")

        module = load_activation_module()
        module.sync_programming_plugin(
            programming_md,
            plugin_skill=plugin_skill,
        )
        changed = module.sync_programming_plugin(
            programming_md,
            plugin_skill=plugin_skill,
        )

        assert changed == []


def test_sync_programming_plugin_does_not_create_repo_plugin_for_fallback_agents_file():
    """Fallback AGENTS.md sources should not create a plugin beside themselves."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        fallback_agents = root / "AGENTS.md"
        fallback_agents.write_text("# Fallback rules\n", encoding="utf-8")

        module = load_activation_module()
        module.sync_programming_plugin(
            fallback_agents,
            home=root / "home",
        )

        assert not (root / "plugins").exists()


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
