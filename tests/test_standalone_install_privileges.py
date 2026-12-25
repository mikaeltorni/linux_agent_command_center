"""test_standalone_install checks: privileges scenarios (split from tests/test_standalone_install.py)."""

from __future__ import annotations
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from test_standalone_install_common import (
    ROOT_DIR,
    _CORE_PROBE,
    _TRACKER_UNINSTALL_PROBE,
    _extract_bash_function,
    _local_imports,
    _python_modules_installed_by_tracker_config,
    _run_core_probe,
    _sibling_checkout,
)


def test_acc_owns_interactive_repeatable_coding_model_configuration():
    """ACC keeps Qwen4-35B-A3B available as an explicit model opt-in.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "lib" / "codex_wrapper.sh").read_text(encoding="utf-8")
    lifecycle = (ROOT_DIR / "lib" / "lifecycle.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    assert "configure_acc_models" in source
    assert "--configure-component models" in source
    assert "LMLA_ADD_MODELS=qwen4-35b-a3b LMLA_MAIN_MODEL=qwen4-35b-a3b" in source
    assert 'p.get("id") == "qwen4-35b-a3b" and p.get("default_install")' in source
    assert "qwen4-35b-a3b" in lifecycle
    assert "INSTALLER_AUTH=1 ensure_linked_repository" in source
    assert "Qwen4-35B-A3B" in components
    assert "A adds URLs/specs" in components
    listing = subprocess.run(
        ["bash", str(ROOT_DIR / "install.sh"), "--list-configurable-components"],
        capture_output=True, text=True, check=False,
    )
    assert listing.returncode == 0, listing.stderr
    assert listing.stdout.splitlines() == ["qwen3_8_27b_model", "tts_announcements"]
    print(None)


def test_linked_installers_delegate_non_interactively():
    """Linked installers must use an explicit noninteractive operation.

The TTS announcements and LM Studio installers both run component_main; with
no selection flag they open their interactive submenu on the inherited TTY
and block, hanging the whole master run.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert 'bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" --prepare-speech' in source
    assert "run_lmstudio_local_agents_installer --default" in source
    assert 'bash "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" "$@"' in source
    print(None)


def test_sudo_user_based_delegations_inherit_privilege():
    """Linked installers that resolve their target user from SUDO_USER must be
invoked with plain bash (inherit the master's sudo), never run_as_target.

run_as_target's `sudo -u` resets SUDO_USER to root inside, so those
installers would resolve root and install into /root (and re-prompt for
sudo). The Codex/Claude setup and LM Studio installers are SUDO_USER-based;
TTS is HOME-based and stays on run_as_target.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert '$4 != "Models"' in source
    assert '$1 != "qwen3_8_27b_model"' in source
    assert '$1 != "custom_coding_model"' in source
    assert 'bash "$CODEX_CLAUDE_SETUP_DIR/install.sh" --select "$selected"' in source
    assert 'run_as_target bash "$CODEX_CLAUDE_SETUP_DIR/install.sh"' not in source
    assert 'run_as_target bash "$ACC_LMSTUDIO_LOCAL_AGENTS_DIR/install.sh"' not in source
    assert 'env CODEX_HOMES="$codex_home" bash "$plugins_installer"' not in source
    # TTS is HOME-based and correctly installs via run_as_target (HOME=target).
    assert 'run_as_target bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" --prepare-speech' in source
    print(None)


def test_lmstudio_log_runner_resolves_bin_dir_from_owner():
    """The generated log runner resolves LMLA_BIN_DIR from the owning repo's
    defaults instead of hardcoding the ~/.lmstudio/bin layout."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "configs/lmstudio/defaults.sh" in source
    assert "LMLA_BIN_DIR" in source
    assert "${lmstudio_bin_dir}/lms" in source
    # The old hardcoded CLI path inside the generated runner must be gone.
    assert 'lms_cli="$TARGET_HOME/.lmstudio/bin/lms"' not in source
