#!/usr/bin/env python3
"""Tests for the Agent Command Center NVIDIA Codex (na/nvi) install helper.

Components:
  - test_nvidia_codex_lib_exists_with_expected_functions(): the helper
    library defines the installer-facing functions consumed by the component
    manifest.
  - test_nvidia_config_toml_targets_nvidia_provider(): the generated
    config.toml points an isolated Codex home at the NVIDIA HTTP provider
    with the configured model and the NVIDIA_API_KEY env_key.
  - test_nvidia_component_registered(): the component manifest registers the
    nvidia_notify_hook row with its install/detect/uninstall functions.

Usage:
  python3 tests/test_nvidia_codex_lib.py
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
NVIDIA_LIB = ROOT_DIR / "lib" / "nvidia_codex.sh"
DEFAULTS = ROOT_DIR / "configs" / "lmstudio" / "defaults.sh"
COMPONENTS = ROOT_DIR / "installer" / "components.sh"


def test_nvidia_codex_lib_exists_with_expected_functions():
    """nvidia_codex.sh should define all installer-facing helper functions."""
    assert NVIDIA_LIB.is_file()
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -euo pipefail",
                    f"source {str(NVIDIA_LIB)!r}",
                    "declare -F install_nvidia_codex_cli refresh_nvidia_notify_hook "
                    "setup_nvidia_notify_hook detect_nvidia_notify_hook "
                    "uninstall_nvidia_notify_hook write_nvidia_config_toml "
                    "write_nvidia_wrapper write_nvidia_plain_wrapper >/dev/null",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_nvidia_config_toml_targets_nvidia_provider():
    """The generated config.toml wires the NVIDIA HTTP provider + model."""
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
                f"source {str(NVIDIA_LIB)!r}",
                f'mkdir -p {tmp!r}/.codex-nvidia',
                f'write_nvidia_config_toml {tmp!r}/.codex-nvidia',
                f'cat {tmp!r}/.codex-nvidia/config.toml',
            ]
        )
        proc = subprocess.run(
            ["bash", "-c", script], cwd=ROOT_DIR, text=True, capture_output=True, check=False
        )
        assert proc.returncode == 0, proc.stderr
        out = proc.stdout
        assert 'model = "deepseek-ai/deepseek-v4-pro"' in out
        assert 'model_provider = "nvidia"' in out
        assert "[model_providers.nvidia]" in out
        assert 'env_key = "NVIDIA_API_KEY"' in out
        # Codex >=0.116 speaks only the Responses API and NVIDIA speaks only Chat
        # Completions, so the config targets the local Responses->Chat proxy
        # (127.0.0.1) with wire_api="responses"; the proxy forwards to NVIDIA.
        assert 'base_url = "http://127.0.0.1:11435/v1"' in out
        assert 'wire_api = "responses"' in out
        # Reasoning traces must be shown (like qa), not hidden.
        assert "model_supports_reasoning_summaries = true" in out
        assert 'model_reasoning_summary = "detailed"' in out
        # base_url must be the local proxy, never the raw NVIDIA endpoint.
        assert 'base_url = "https://integrate.api.nvidia.com/v1"' not in out


def test_nvidia_component_registered():
    """The component manifest registers the nvidia_notify_hook row."""
    text = COMPONENTS.read_text(encoding="utf-8")
    assert "nvidia_notify_hook|" in text
    assert "setup_nvidia_notify_hook" in text
    assert "detect_nvidia_notify_hook" in text
    assert "uninstall_nvidia_notify_hook" in text


def test_existing_nvidia_runtime_is_realigned_to_main_before_refresh():
    """Existing NVIDIA installs should not keep an older Codex binary."""
    source = NVIDIA_LIB.read_text(encoding="utf-8")
    body = source.split("setup_nvidia_notify_hook() {", 1)[1].split("\n}", 1)[0]

    install_call = 'acc_install_main_codex_runtime "$NVIDIA_CODEX_NPM_PREFIX"'
    assert install_call in body
    assert body.index(install_call) < body.index("refresh_nvidia_notify_hook")


if __name__ == "__main__":
    test_nvidia_codex_lib_exists_with_expected_functions()
    test_nvidia_config_toml_targets_nvidia_provider()
    test_nvidia_component_registered()
    print("ok")
