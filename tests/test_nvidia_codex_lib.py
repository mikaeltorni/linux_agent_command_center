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


from rust_tools import tool_path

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


def test_nvidia_proxy_host_loopback_guard():
    """nvidia_proxy_host_is_loopback accepts only 127.0.0.1/::1/localhost."""
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -uo pipefail",
                    "msg() { printf '%s\\n' \"$*\" >&2; }",
                    f"source {str(NVIDIA_LIB)!r}",
                    'for good in 127.0.0.1 ::1 localhost [::1] LOCALHOST "127.0.0.1"; do',
                    "  NVIDIA_CODEX_PROXY_HOST=\"$good\"",
                    "  nvidia_proxy_host_is_loopback || { echo \"REJECTED-LOOPBACK:$good\"; exit 1; }",
                    "done",
                    'for bad in "" 0.0.0.0 192.168.1.5 10.0.0.5 example.com 127.0.0.1.evil.com ::; do',
                    "  NVIDIA_CODEX_PROXY_HOST=\"$bad\"",
                    "  if nvidia_proxy_host_is_loopback; then echo \"ACCEPTED-NON-LOOPBACK:$bad\"; exit 1; fi",
                    "done",
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_install_nvidia_responses_proxy_refuses_non_loopback_host():
    """install_nvidia_responses_proxy fails closed on a non-loopback proxy host."""
    tool_path("nvidia-responses-proxy")  # The fake runner skips the build.
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -uo pipefail",
                        f"export TARGET_HOME={tmp!r}",
                        'msg() { printf \'%s\\n\' "$*" >&2; }',
                        'run_as_target() {',
                        '  printf \'%s\\n\' "$*" >> "$LOG"',
                        '  case "$1" in',
                        '    mkdir|install) "$@" ;;',
                        '    tee) shift; cat > "$1" ;;',
                        '    *) return 0 ;;',
                        '  esac',
                        '}',
                        f"source {str(NVIDIA_LIB)!r}",
                        f'LOG={tmp!r}/calls.log',
                        f'SERVICE={tmp!r}/.config/systemd/user/nvidia-responses-proxy.service',
                        'NVIDIA_CODEX_PROXY_SERVICE=nvidia-responses-proxy.service',
                        'NVIDIA_CODEX_PROXY_PORT=11435',
                        'NVIDIA_CODEX_BASE_URL=https://integrate.api.nvidia.com/v1',
                        # Non-loopback host: install must refuse before writing anything.
                        'NVIDIA_CODEX_PROXY_HOST=0.0.0.0',
                        'NVIDIA_CODEX_PROVIDER_BASE_URL="http://${NVIDIA_CODEX_PROXY_HOST}:${NVIDIA_CODEX_PROXY_PORT}/v1"',
                        'if install_nvidia_responses_proxy; then echo NON-LOOPBACK-ACCEPTED; exit 1; fi',
                        '[ ! -e "$SERVICE" ] || { echo SERVICE-WRITTEN-DESPITE-GUARD; exit 1; }',
                        # Loopback host: install proceeds and bakes the loopback host into the unit.
                        'NVIDIA_CODEX_PROXY_HOST=127.0.0.1',
                        'NVIDIA_CODEX_PROVIDER_BASE_URL="http://${NVIDIA_CODEX_PROXY_HOST}:${NVIDIA_CODEX_PROXY_PORT}/v1"',
                        'install_nvidia_responses_proxy || { echo LOOPBACK-REJECTED; exit 1; }',
                        'grep -F "Environment=NVIDIA_PROXY_HOST=127.0.0.1" "$SERVICE" >/dev/null',
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "loopback only" in proc.stderr


def test_nvidia_proxy_upstream_allowlist_guard():
    """nvidia_proxy_upstream_allowed accepts only the NVIDIA integrate API prefix.

    The default, bare host, /v1 and other sub-paths pass; empty resolves to the
    default; other hosts, look-alikes, userinfo tricks and non-https schemes are
    rejected fail-closed.
    """
    proc = subprocess.run(
        [
            "bash",
            "-c",
            "\n".join(
                [
                    "set -uo pipefail",
                    "msg() { printf '%s\\n' \"$*\" >&2; }",
                    f"source {str(NVIDIA_LIB)!r}",
                    'for good in "https://integrate.api.nvidia.com/v1" "https://integrate.api.nvidia.com" "https://integrate.api.nvidia.com/" "https://integrate.api.nvidia.com/v2" ""; do',
                    '  NVIDIA_CODEX_BASE_URL="$good"',
                    "  nvidia_proxy_upstream_allowed || { echo \"REJECTED-ALLOWED:$good\"; exit 1; }",
                    "done",
                    'for bad in "https://evil.example.com/v1" "http://integrate.api.nvidia.com/v1" "https://integrate.api.nvidia.com.evil.com/" "https://integrate.api.nvidia.com@evil.com/" "file:///tmp/x" "127.0.0.1:11435"; do',
                    '  NVIDIA_CODEX_BASE_URL="$bad"',
                    "  if nvidia_proxy_upstream_allowed; then echo \"ACCEPTED-BAD:$bad\"; exit 1; fi",
                    "done",
                    'NVIDIA_CODEX_BASE_URL=""',
                    '[ "$(nvidia_proxy_upstream)" = "https://integrate.api.nvidia.com/v1" ] || { echo BAD-DEFAULT; exit 1; }',
                    'NVIDIA_CODEX_BASE_URL="https://integrate.api.nvidia.com/v1/"',
                    '[ "$(nvidia_proxy_upstream)" = "https://integrate.api.nvidia.com/v1" ] || { echo BAD-RESOLVE; exit 1; }',
                ]
            ),
        ],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_install_nvidia_responses_proxy_refuses_non_allowlisted_upstream():
    """install_nvidia_responses_proxy fails closed on a non-allowlisted upstream.

    A non-allowlisted NVIDIA_CODEX_BASE_URL aborts before the unit is written;
    an empty value falls back to the default and is baked into the unit; an
    allowlisted sub-path is accepted verbatim.
    """
    tool_path("nvidia-responses-proxy")  # The fake runner skips the build.
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.run(
            [
                "bash",
                "-c",
                "\n".join(
                    [
                        "set -uo pipefail",
                        f"export TARGET_HOME={tmp!r}",
                        'msg() { printf \'%s\\n\' "$*" >&2; }',
                        'run_as_target() {',
                        '  printf \'%s\\n\' "$*" >> "$LOG"',
                        '  case "$1" in',
                        '    mkdir|install) "$@" ;;',
                        '    tee) shift; cat > "$1" ;;',
                        '    *) return 0 ;;',
                        '  esac',
                        '}',
                        f"source {str(NVIDIA_LIB)!r}",
                        f'LOG={tmp!r}/calls.log',
                        f'SERVICE={tmp!r}/.config/systemd/user/nvidia-responses-proxy.service',
                        'NVIDIA_CODEX_PROXY_SERVICE=nvidia-responses-proxy.service',
                        'NVIDIA_CODEX_PROXY_PORT=11435',
                        'NVIDIA_CODEX_PROXY_HOST=127.0.0.1',
                        'NVIDIA_CODEX_PROVIDER_BASE_URL="http://${NVIDIA_CODEX_PROXY_HOST}:${NVIDIA_CODEX_PROXY_PORT}/v1"',
                        # Non-allowlisted upstream: install must refuse before writing anything.
                        'NVIDIA_CODEX_BASE_URL=https://evil.example.com/v1',
                        'if install_nvidia_responses_proxy; then echo EVIL-UPSTREAM-ACCEPTED; exit 1; fi',
                        '[ ! -e "$SERVICE" ] || { echo SERVICE-WRITTEN-DESPITE-GUARD; exit 1; }',
                        # Empty upstream falls back to the default in the generated unit.
                        'NVIDIA_CODEX_BASE_URL=""',
                        'install_nvidia_responses_proxy || { echo EMPTY-DEFAULT-REJECTED; exit 1; }',
                        'grep -F "Environment=NVIDIA_PROXY_UPSTREAM=https://integrate.api.nvidia.com/v1" "$SERVICE" >/dev/null',
                        # Allowlisted sub-path is accepted and baked in verbatim.
                        'NVIDIA_CODEX_BASE_URL=https://integrate.api.nvidia.com/v2',
                        'install_nvidia_responses_proxy || { echo ALLOWLISTED-REJECTED; exit 1; }',
                        'grep -F "Environment=NVIDIA_PROXY_UPSTREAM=https://integrate.api.nvidia.com/v2" "$SERVICE" >/dev/null',
                    ]
                ),
            ],
            cwd=ROOT_DIR,
            text=True,
            capture_output=True,
            check=False,
        )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "allowlisted" in proc.stderr


if __name__ == "__main__":
    test_nvidia_codex_lib_exists_with_expected_functions()
    test_nvidia_config_toml_targets_nvidia_provider()
    test_nvidia_component_registered()
    print("ok")
