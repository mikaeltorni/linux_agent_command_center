"""Compatibility tests for the retired prompt-injection helper."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4


ROOT_DIR = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT_DIR / "scripts" / "agent_command_center_activation.py"


def load_activation_module():
    """Import the compatibility helper module under a unique test name."""
    spec = spec_from_file_location(f"activation_test_{uuid4().hex}", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to create import spec for activation module")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_inject_programming_instructions_is_a_noop(tmp_path: Path):
    """Launch prompts remain unchanged and contain no skill command."""
    module = load_activation_module()
    messages: list[str] = []

    result = module.inject_programming_instructions(
        "prompt", str(tmp_path), kind="claude", append_log=messages.append
    )

    assert result == "prompt"
    assert "$general-programming-guidelines" not in result
    assert "/general-programming-guidelines" not in result
    assert any("disabled" in message for message in messages)


def test_activation_module_imports_from_installed_bin_layout(tmp_path: Path):
    """The retired compatibility module still imports from a flat bin dir."""
    runtime_bin = tmp_path / "bin"
    runtime_bin.mkdir()
    shutil.copy2(MODULE_PATH, runtime_bin / "agent_command_center_activation.py")
    shutil.copy2(ROOT_DIR / "scripts" / "acc_logging_utils.py", runtime_bin / "acc_logging_utils.py")

    probe = (
        "import agent_command_center_activation as activation\n"
        "assert activation.inject_programming_instructions('task', '/repo') == 'task'\n"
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


def test_agents_merge_automation_is_removed():
    """The runtime must not expose or ship AGENTS.md merge automation."""
    module = load_activation_module()

    assert not hasattr(module, "activate_agent_instructions")
    assert not hasattr(module, "resolve_activation_script")
    assert not (ROOT_DIR / "scripts" / "activate_agent_instructions.sh").exists()
