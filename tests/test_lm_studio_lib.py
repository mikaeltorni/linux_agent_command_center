#!/usr/bin/env python3
"""Tests for Agent Command Center LM Studio installation helpers.

Components:
  - run_bash(): Execute bash snippets from the Agent Command Center root.
  - test_configure_lmstudio_local_agents_writes_boot_assets(): Verifies the
    shared LM Studio helper writes serve.env, boot script, and systemd service
    files without depending on the installation_scripts repository.
  - test_install_lm_studio_function_is_owned_by_acc(): Verifies the LM Studio
    AppImage installer entrypoint lives in this repository.

Usage:
  python3 tests/test_lm_studio_lib.py
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent


def run_bash(script: str) -> subprocess.CompletedProcess[str]:
    """Run a bash snippet from the project root.

    Args:
        script: Bash source to execute with `bash -c`.

    Returns:
        CompletedProcess containing stdout, stderr, and exit status.
    """
    return subprocess.run(
        ["bash", "-c", script],
        cwd=ROOT_DIR,
        text=True,
        capture_output=True,
        check=False,
    )


def test_configure_lmstudio_local_agents_writes_boot_assets():
    """The ACC LM Studio helper should write the runtime boot assets."""
    with tempfile.TemporaryDirectory() as td:
        home = Path(td) / "home"
        home.mkdir()
        proc = run_bash(
            "\n".join(
                [
                    "set -euo pipefail",
                    "PATH=/usr/bin:/bin",
                    f"TARGET_HOME={str(home)!r}",
                    "TARGET_USER=$(id -un)",
                    "TARGET_UID=$(id -u)",
                    "RUNTIME_DIR=/run/user/$TARGET_UID",
                    "USER_BUS=unix:path=$RUNTIME_DIR/bus",
                    "DISPLAY_VAL=:0",
                    f"SCRIPT_DIR={str(ROOT_DIR)!r}",
                    f"CONFIG_DIR={str(ROOT_DIR / 'configs')!r}",
                    "QWEN_CODEX_LMSTUDIO_MODEL=nex-n2-mini@q3_k_xl",
                    "LMSTUDIO_BOOT_PRELOAD=1",
                    "LMSTUDIO_DOWNLOAD_MODELS=0",
                    "LMSTUDIO_BOOT_CONTEXT=163840",
                    "LMSTUDIO_CODING_AGENT_GPU=max",
                    "LMSTUDIO_CODING_AGENT_PARALLEL=1",
                    "LMSTUDIO_BOOT_LOAD_EXTRA=",
                    "LMSTUDIO_CUDA_VISIBLE_DEVICES=0",
                    "LMSTUDIO_LLM_RUNTIME_ALIAS=llama.cpp-linux-x86_64-nvidia-cuda12-avx2@2.13.0",
                    "LMSTUDIO_SERVER_START_EXTRA=",
                    "LMSTUDIO_USER_SERVICE_NAME=lmstudio-serve.service",
                    "msg() { :; }",
                    "run_as_target() { \"$@\"; }",
                    "reload_systemd_daemon() { :; }",
                    "enable_systemd_service() { :; }",
                    "source lib/lm_studio.sh",
                    "configure_lm_studio_local_agents",
                    "grep -F 'LMSTUDIO_BOOT_LOAD_MODEL=\"nex-n2-mini\"' \"$TARGET_HOME/.config/lm-studio/serve.env\"",
                    "grep -F 'LMSTUDIO_CUDA_VISIBLE_DEVICES=\"0\"' \"$TARGET_HOME/.config/lm-studio/serve.env\"",
                    "grep -F 'LMSTUDIO_DAEMON_SETTLE_SECONDS=\"8\"' \"$TARGET_HOME/.config/lm-studio/serve.env\"",
                    "! grep -F 'LMSTUDIO_AUTOCOMPLETE_' \"$TARGET_HOME/.config/lm-studio/serve.env\"",
                    "grep -F 'resolve_lmstudio_load_key()' \"$TARGET_HOME/.local/bin/lmstudio-boot.sh\"",
                    "grep -F 'Required coding model did not remain loaded' \"$TARGET_HOME/.local/bin/lmstudio-boot.sh\"",
                    "grep -F 'Required coding model not found locally' \"$TARGET_HOME/.local/bin/lmstudio-boot.sh\"",
                    "grep -F 'runtime select \"${LMSTUDIO_LLM_RUNTIME_ALIAS}\"' \"$TARGET_HOME/.local/bin/lmstudio-boot.sh\"",
                    "grep -F '. \"$HOME/.config/agent-command-center/configs/lmstudio/defaults.sh\"' \"$TARGET_HOME/.local/bin/lmstudio-boot.sh\"",
                    "grep -F '. \"$HOME/.config/linux-programming-setup/lmstudio/autocomplete.env\"' \"$TARGET_HOME/.local/bin/lmstudio-boot.sh\"",
                    "grep -F 'ExecStart=' \"$TARGET_HOME/.config/systemd/user/lmstudio-serve.service\"",
                    "test -f \"$TARGET_HOME/.config/agent-command-center/configs/lmstudio/defaults.sh\"",
                    "test -x \"$TARGET_HOME/.local/bin/lmstudio-model\"",
                    "test -x \"$TARGET_HOME/.local/bin/nex\"",
                    "test -x \"$TARGET_HOME/.local/bin/ornstein\"",
                    "grep -F \"exec \\\"$TARGET_HOME/.local/bin/agent-command-center\\\" \\\"qa\\\" \\\"\\$@\\\"\" \"$TARGET_HOME/.local/bin/nex\"",
                    "grep -F \"exec \\\"$TARGET_HOME/.local/bin/agent-command-center\\\" \\\"\\$@\\\"\" \"$TARGET_HOME/.local/bin/nex\"",
                    "! grep -F \"exec \\\"$TARGET_HOME/.local/bin/qwen\\\"\" \"$TARGET_HOME/.local/bin/nex\"",
                ]
            )
        )
        assert proc.returncode == 0, proc.stderr


def test_install_lm_studio_function_is_owned_by_acc():
    """The LM Studio AppImage installer should be defined in Agent Command Center."""
    source = (ROOT_DIR / "lib" / "lm_studio.sh").read_text(encoding="utf-8")
    assert "install_lm_studio()" in source
    assert "installers.lmstudio.ai/linux" in source
    assert "/opt/lm-studio" in source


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
