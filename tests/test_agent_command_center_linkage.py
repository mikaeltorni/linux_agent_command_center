#!/usr/bin/env python3
"""Regression tests for the installation_scripts Agent Command Center bridge.

Components:
  - test_install_sh_uses_single_agent_command_center_entrypoint(): Verifies the
    installer has one local source entrypoint for the cloned command center.
  - test_install_sh_clones_agent_command_center(): Verifies the external repo
    remains in the clone list.
  - test_agent_details_are_not_installer_steps(): Verifies install.sh uses only
    high-level command-center bundle steps.
  - test_bridge_sources_desktop_boundary(): Verifies the local bridge reaches
    the cloned desktop installer boundary.
  - test_bridge_lazy_loads_after_clone(): Verifies fresh installs can source the
    bridge before clone_all_repos creates the external checkout.
  - test_bridge_missing_clone_is_noop(): Verifies a missing clone does not crash
    early setup.
  - test_bridge_resolves_agent_scripts_after_clone(): Verifies moved scripts
    resolve through the single local bridge.

Usage:
  python3 tests/test_agent_command_center_linkage.py
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
BRIDGE = ROOT_DIR / "lib" / "agent_command_center.sh"


def run_bash(script: str) -> subprocess.CompletedProcess[str]:
    """Run a bash snippet from the project root."""
    return subprocess.run(
        ["bash", "-c", script],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )


def test_install_sh_uses_single_agent_command_center_entrypoint():
    """install.sh should source exactly one local Agent Command Center bridge."""
    source = (ROOT_DIR / "install.sh").read_text(encoding="utf-8")

    assert 'source "$SCRIPT_DIR/lib/agent_command_center.sh"' in source
    assert "lib/ai_tools.sh" not in source
    assert "lib/codex_agent_tracker.sh" not in source
    assert "lib/qwen_codex.sh" not in source


def test_install_sh_clones_agent_command_center():
    """install.sh should keep cloning the external Agent Command Center repo."""
    source = (ROOT_DIR / "install.sh").read_text(encoding="utf-8")

    assert '["mikaeltorni/agent_command_center"]="$TARGET_HOME/projects/agent_command_center"' in source
    assert 'AGENT_COMMAND_CENTER_DIR="${TARGET_HOME}/projects/agent_command_center"' in source


def test_agent_details_are_not_installer_steps():
    """Installer step lists should use command-center bundles, not detailed agent helpers."""
    source = (ROOT_DIR / "install.sh").read_text(encoding="utf-8")

    install_steps = source.split("local install_steps=(", 1)[1].split(")", 1)[0]
    config_steps = source.split("local config_steps=(", 1)[1].split(")", 1)[0]

    assert "install_agent_command_center_components" in install_steps
    assert "configure_agent_command_center_runtime" in install_steps
    assert "refresh_agent_command_center_configs" in config_steps

    detailed_terms = [
        "install_agent_command_center_local_" + "cli",
        "install_agent_command_center_codex_" + "notify_hook",
        "install_" + "codex_cli",
        "install_shared_" + "codex_skills",
        "configure_lm_studio_local_" + "agents",
        "regenerate_agent_" + "command_center_local_" + "config",
        "regenerate_agent_" + "command_center_model_" + "catalog",
    ]
    for term in detailed_terms:
        assert term not in install_steps
        assert term not in config_steps


def test_agent_defaults_are_not_installer_owned():
    """Codex/Qwen status and home defaults should live in Agent Command Center."""
    source = (ROOT_DIR / "install.sh").read_text(encoding="utf-8")

    qwen_home_assignment = "QWEN_" + "CODEX_HOME="
    codex_status_assignment = "CODEX_" + "STATUS_LINE=("

    assert qwen_home_assignment not in source
    assert codex_status_assignment not in source


def test_bridge_sources_desktop_boundary():
    """The bridge should source the external desktop installer boundary."""
    with tempfile.TemporaryDirectory() as td:
        acc_dir = Path(td) / "agent_command_center"
        lib_dir = acc_dir / "lib"
        lib_dir.mkdir(parents=True)
        (lib_dir / "desktop_installer.sh").write_text(
            "install_agent_command_center_components() { printf 'external-install\\n'; }\n"
            "configure_agent_command_center_runtime() { printf 'external-runtime\\n'; }\n"
            "refresh_agent_command_center_configs() { printf 'external-refresh\\n'; }\n",
            encoding="utf-8",
        )

        proc = run_bash(
            "\n".join(
                [
                    "set -euo pipefail",
                    f"AGENT_COMMAND_CENTER_DIR={str(acc_dir)!r}",
                    "msg() { printf 'msg:%s\\n' \"$*\"; }",
                    "source lib/agent_command_center.sh",
                    "install_agent_command_center_components",
                    "configure_agent_command_center_runtime",
                    "refresh_agent_command_center_configs",
                ]
            )
        )

    assert proc.returncode == 0, proc.stderr
    assert "external-install" in proc.stdout
    assert "external-runtime" in proc.stdout
    assert "external-refresh" in proc.stdout


def test_bridge_lazy_loads_after_clone():
    """The bridge should load the external boundary when the clone appears later."""
    with tempfile.TemporaryDirectory() as td:
        acc_dir = Path(td) / "agent_command_center"
        lib_dir = acc_dir / "lib"
        proc = run_bash(
            "\n".join(
                [
                    "set -euo pipefail",
                    f"AGENT_COMMAND_CENTER_DIR={str(acc_dir)!r}",
                    "msg() { printf 'msg:%s\\n' \"$*\"; }",
                    "source lib/agent_command_center.sh",
                    f"mkdir -p {str(lib_dir)!r}",
                    "cat > " + repr(str(lib_dir / "desktop_installer.sh")) + " <<'EOF'",
                    "install_agent_command_center_components() { printf 'late-install\\n'; }",
                    "configure_agent_command_center_runtime() { printf 'late-runtime\\n'; }",
                    "refresh_agent_command_center_configs() { printf 'late-refresh\\n'; }",
                    "EOF",
                    "install_agent_command_center_components",
                    "configure_agent_command_center_runtime",
                    "refresh_agent_command_center_configs",
                ]
            )
        )

    assert proc.returncode == 0, proc.stderr
    assert "late-install" in proc.stdout
    assert "late-runtime" in proc.stdout
    assert "late-refresh" in proc.stdout


def test_bridge_missing_clone_is_noop():
    """The bridge should define no-op bundle functions when the external clone is missing."""
    proc = run_bash(
        "\n".join(
            [
                "set -euo pipefail",
                "AGENT_COMMAND_CENTER_DIR=/tmp/does-not-exist-agent-command-center",
                "msg() { printf 'msg:%s\\n' \"$*\"; }",
                "source lib/agent_command_center.sh",
                "install_agent_command_center_components",
                "configure_agent_command_center_runtime",
                "refresh_agent_command_center_configs",
                "declare -F install_agent_command_center_components configure_agent_command_center_runtime refresh_agent_command_center_configs >/dev/null",
            ]
        )
    )

    assert proc.returncode == 0, proc.stderr
    assert "desktop agent features disabled" in proc.stdout


def test_bridge_resolves_agent_scripts_after_clone():
    """The single bridge should resolve moved scripts from the cloned repo."""
    with tempfile.TemporaryDirectory() as td:
        acc_dir = Path(td) / "agent_command_center"
        scripts_dir = acc_dir / "scripts"
        proc = run_bash(
            "\n".join(
                [
                    "set -euo pipefail",
                    f"AGENT_COMMAND_CENTER_DIR={str(acc_dir)!r}",
                    f"SCRIPT_DIR={str(ROOT_DIR)!r}",
                    "msg() { printf 'msg:%s\\n' \"$*\"; }",
                    "source lib/agent_command_center.sh",
                    f"mkdir -p {str(scripts_dir)!r}",
                    f"touch {str(scripts_dir / 'notify_agent.py')!r}",
                    "agent_command_center_script notify_agent.py",
                ]
            )
        )

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == str(scripts_dir / "notify_agent.py"), proc.stdout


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
