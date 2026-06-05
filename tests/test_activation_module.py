#!/usr/bin/env python3
"""Tests for Agent Command Center activation helpers.

Components:
  - load_activation_module(): Imports the standalone activation helper module.
  - test_activate_agent_instructions_passes_env_and_logs_failures(): Verifies
    command-specific environment propagation and failure diagnostics.
  - test_configured_fallback_programming_and_activation_script(): Verifies
    project-local files fall back to shared command-center configuration.

Usage:
  python3 tests/test_activation_module.py
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4


ROOT_DIR = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT_DIR / "scripts" / "agent_command_center_activation.py"
ACTIVATION_SCRIPT_PATH = ROOT_DIR / "scripts" / "activate_agent_instructions.sh"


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


def test_activate_agent_instructions_passes_env_and_logs_failures():
    """activate_agent_instructions should pass QA=1 and log subprocess failures."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        scripts = project / "scripts"
        scripts.mkdir(parents=True)
        (project / "programming.md").write_text("## THE MAIN AGENTIC WORK LOOP\n", encoding="utf-8")
        activation_script = scripts / "activate_agent_instructions.sh"
        activation_script.write_text(
            "\n".join(
                [
                    "#!/usr/bin/env bash",
                    'printf "QA=%s\\nPROJECT_PATH=%s\\nPWD=%s\\n" "${QA:-}" "${PROJECT_PATH:-}" "$PWD" > activation.env',
                    'printf "stdout marker\\n"',
                    'printf "stderr marker\\n" >&2',
                    "exit 7",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        module = load_activation_module()
        log_lines: list[str] = []
        module.activate_agent_instructions(str(project), "qa", append_log=log_lines.append)

        env_text = (project / "activation.env").read_text(encoding="utf-8")
        assert "QA=1\n" in env_text, env_text
        assert f"PROJECT_PATH={project}\n" in env_text, env_text
        assert f"PWD={project}\n" in env_text, env_text

        log_text = "\n".join(log_lines)
        assert "agent activation failed" in log_text, log_text
        assert "agent=qa" in log_text, log_text
        assert "env=QA" in log_text, log_text
        assert "returncode=7" in log_text, log_text
        assert "stdout marker" in log_text, log_text
        assert "stderr marker" in log_text, log_text


def test_configured_fallback_programming_and_activation_script():
    """Projects without local copies should use configured shared files."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        shared = root / "shared"
        project.mkdir()
        shared.mkdir()
        programming_md = shared / "programming.md"
        programming_md.write_text("## THE MAIN AGENTIC WORK LOOP\nshared instructions\n", encoding="utf-8")
        activation_script = shared / "activate_agent_instructions.sh"
        activation_script.write_text(
            "\n".join(
                [
                    "#!/usr/bin/env bash",
                    'printf "CA=%s\\nPROJECT_PATH=%s\\nPROGRAMMING_MD=%s\\n" "${CA:-}" "${PROJECT_PATH:-}" "${PROGRAMMING_MD:-}" > activation.env',
                    "",
                ]
            ),
            encoding="utf-8",
        )

        module = load_activation_module()
        with temporary_env(
            AGENT_COMMAND_CENTER_PROGRAMMING_MD=str(programming_md),
            AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT=str(activation_script),
        ):
            enriched = module.inject_programming_instructions("prompt", str(project), append_log=lambda _msg: None)
            module.activate_agent_instructions(str(project), "ca", append_log=lambda _msg: None)

        assert "shared instructions" in enriched, enriched
        env_text = (project / "activation.env").read_text(encoding="utf-8")
        assert "CA=1\n" in env_text, env_text
        assert f"PROJECT_PATH={project}\n" in env_text, env_text
        assert f"PROGRAMMING_MD={programming_md}\n" in env_text, env_text


def test_activation_maps_ka_to_kilo_agent():
    """Kilo Agent launches should activate with KA=1 like other agent helpers."""
    source = MODULE_PATH.read_text(encoding="utf-8")
    shell_source = ACTIVATION_SCRIPT_PATH.read_text(encoding="utf-8")

    assert '"ka": "KA"' in source
    assert "[KA]=\"Kilo Agent\"" in shell_source


def test_sync_programming_plugin_updates_codex_and_kilo_instruction_files():
    """Shared programming instructions should refresh both agent runtimes."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        programming_md = root / "programming.md"
        plugin_skill = root / "plugin" / "skills" / "programming-guidelines" / "SKILL.md"
        kilo_agents = root / ".config" / "kilo" / "AGENTS.md"
        programming_md.write_text("# Canonical rules\n\nUse tests first.\n", encoding="utf-8")

        module = load_activation_module()
        changed = module.sync_programming_plugin(
            programming_md,
            plugin_skill=plugin_skill,
            kilo_agents_md=kilo_agents,
        )

        assert changed == [plugin_skill, kilo_agents]
        assert "name: programming-guidelines" in plugin_skill.read_text(encoding="utf-8")
        assert "Use tests first." in plugin_skill.read_text(encoding="utf-8")
        assert kilo_agents.read_text(encoding="utf-8") == programming_md.read_text(encoding="utf-8")


def test_sync_programming_plugin_is_idempotent():
    """Unchanged programming instructions should not rewrite synchronized files."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        programming_md = root / "programming.md"
        plugin_skill = root / "plugin" / "skills" / "programming-guidelines" / "SKILL.md"
        kilo_agents = root / ".config" / "kilo" / "AGENTS.md"
        programming_md.write_text("# Canonical rules\n", encoding="utf-8")

        module = load_activation_module()
        module.sync_programming_plugin(
            programming_md,
            plugin_skill=plugin_skill,
            kilo_agents_md=kilo_agents,
        )
        changed = module.sync_programming_plugin(
            programming_md,
            plugin_skill=plugin_skill,
            kilo_agents_md=kilo_agents,
        )

        assert changed == []


def test_sync_programming_plugin_does_not_create_repo_plugin_for_fallback_agents_file():
    """Fallback AGENTS.md sources should not create a plugin beside themselves."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        fallback_agents = root / "AGENTS.md"
        kilo_agents = root / ".config" / "kilo" / "AGENTS.md"
        fallback_agents.write_text("# Fallback rules\n", encoding="utf-8")

        module = load_activation_module()
        module.sync_programming_plugin(
            fallback_agents,
            kilo_agents_md=kilo_agents,
            home=root / "home",
        )

        assert not (root / "plugins").exists()


def test_activation_script_respects_project_path_and_programming_override():
    """Activation script should merge shared programming.md into target AGENTS.md."""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "project"
        shared = root / "shared"
        project.mkdir()
        shared.mkdir()
        (project / "AGENTS.md").write_text("# Project Rules\n\nKeep this project rule.\n", encoding="utf-8")
        programming_md = shared / "programming.md"
        programming_md.write_text(
            "\n".join(
                [
                    "# AGENT (Codex) Instructions",
                    "",
                    "## THE MAIN AGENTIC WORK LOOP",
                    "Use TDD.",
                    "",
                    "## Agent Environment Variable Activation & AGENTS.md Merge Automation",
                    "Activation docs.",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        proc = subprocess.run(
            ["bash", str(ACTIVATION_SCRIPT_PATH)],
            cwd=project,
            env={**os.environ, "CA": "1", "PROJECT_PATH": str(project), "PROGRAMMING_MD": str(programming_md)},
            capture_output=True,
            text=True,
            check=False,
        )

        agents_text = (project / "AGENTS.md").read_text(encoding="utf-8")
        assert proc.returncode == 0, proc.stderr
        assert "## THE MAIN AGENTIC WORK LOOP" in agents_text
        assert "Keep this project rule." in agents_text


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
