#!/usr/bin/env python3
"""Tests for the Agent Command Center OpenRouter Codex (oa/openr) install helper.

Components:
  - test_openrouter_codex_lib_exists_with_expected_functions(): the helper
    library defines the installer-facing functions consumed by the component
    manifest.
  - test_openrouter_config_toml_targets_openrouter_provider(): the generated
    config.toml points an isolated Codex home at the OpenRouter HTTP provider
    with the configured model and the OPENROUTER_API_KEY env_key.
  - test_openrouter_component_registered(): the component manifest registers the
    openrouter_notify_hook row with its install/detect/uninstall functions.

Usage:
  python3 tests/test_openrouter_codex_lib.py
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
OPENROUTER_LIB = ROOT_DIR / "lib" / "openrouter_codex.sh"
DEFAULTS = ROOT_DIR / "configs" / "lmstudio" / "defaults.sh"
COMPONENTS = ROOT_DIR / "installer" / "components.sh"


def test_openrouter_codex_lib_exists_with_expected_functions():
    """openrouter_codex.sh should define all installer-facing helper functions."""
    assert OPENROUTER_LIB.is_file()
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(OPENROUTER_LIB)!r}",
                    "declare -F install_openrouter_codex_cli refresh_openrouter_notify_hook "
                    "setup_openrouter_notify_hook detect_openrouter_notify_hook "
                    "uninstall_openrouter_notify_hook write_openrouter_config_toml "
                    "write_openrouter_wrapper write_openrouter_plain_wrapper >/dev/null",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_openrouter_hook_refreshes_tracking_without_plain_openr_provisioning():
    """openrouter_notify_hook should not provision plain openr at refresh time."""
    source = OPENROUTER_LIB.read_text(encoding="utf-8")
    setup_body = source.split("setup_openrouter_notify_hook()", 1)[1].split("\n}", 1)[0]
    refresh_body = source.split("refresh_openrouter_notify_hook() {", 1)[1].split(
        "# regenerate_openrouter_model_catalog", 1
    )[0]
    assert "install_openrouter_codex_cli" not in setup_body
    assert "refresh_openrouter_notify_hook" in setup_body
    assert "write_openrouter_plain_wrapper" not in refresh_body
    assert "write_openrouter_wrapper" in refresh_body


def test_openrouter_config_toml_targets_openrouter_provider():
    """The generated config.toml wires the OpenRouter HTTP provider + model."""
    with tempfile.TemporaryDirectory() as tmp:
        script = "\n".join(
            [
                "set -euo pipefail",
                f'export TARGET_HOME={tmp!r}',
                "run_as_target() { \"$@\"; }",
                "msg() { :; }",
                "log() { :; }",
                'toml_string_array() { printf "[]"; }',
                f"source {str(DEFAULTS)!r}",
                "agent_command_center_apply_target_defaults",
                f"source {str(OPENROUTER_LIB)!r}",
                f'mkdir -p {tmp!r}/.codex-openrouter',
                f'write_openrouter_config_toml {tmp!r}/.codex-openrouter',
                f'cat {tmp!r}/.codex-openrouter/config.toml',
            ]
        )
        proc = subprocess.run(
            ["bash", "-c", script], cwd=ROOT_DIR, text=True, capture_output=True, check=False
        )
        assert proc.returncode == 0, proc.stderr
        out = proc.stdout
        assert 'model = "tencent/hy3:free"' in out
        assert 'model_provider = "openrouter"' in out
        assert "[model_providers.openrouter]" in out
        assert 'base_url = "https://openrouter.ai/api/v1"' in out
        assert 'env_key = "OPENROUTER_API_KEY"' in out


def test_openrouter_component_registered():
    """The component manifest registers the openrouter_notify_hook row."""
    text = COMPONENTS.read_text(encoding="utf-8")
    assert "openrouter_notify_hook|" in text
    assert "setup_openrouter_notify_hook" in text
    assert "detect_openrouter_notify_hook" in text
    assert "uninstall_openrouter_notify_hook" in text


if __name__ == "__main__":
    test_openrouter_codex_lib_exists_with_expected_functions()
    test_openrouter_config_toml_targets_openrouter_provider()
    test_openrouter_component_registered()
    print("ok")
