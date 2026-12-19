"""test_standalone_install checks: deps_order scenarios (split from tests/test_standalone_install.py)."""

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


def test_window_focus_renderer_is_a_linked_install_dependency():
    """Verify ACC delegates only the focus outline before installing its runtime.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert 'acc_install_owner_path "${WINDOW_SELECTION_INDICATOR_DIR:-}" linux_window_selection_indicator install.sh' in installer
    assert 'bash "$WINDOW_SELECTION_INDICATOR_DIR/install.sh" --select outline' in installer
    main = installer[installer.index("main() {"):]
    assert main.index("install_window_selection_indicator_dependency") < main.index("preinstall_agent_command_center_runtime")
    assert not list(ROOT_DIR.glob("**/window-selection-indicator@local/extension.js"))
    print(None)


def test_installer_sources_repo_paths_before_launcher_libraries():
    """repo_paths.sh must load first so every launcher lib shares one resolver."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )

    assert 'source "$SCRIPT_DIR/lib/repo_paths.sh"' in source
    assert source.index('source "$SCRIPT_DIR/lib/repo_paths.sh"') < source.index(
        'source "$SCRIPT_DIR/lib/openrouter_codex.sh"'
    )


def test_launcher_libraries_share_the_repo_paths_resolver():
    """openrouter/nvidia libs must delegate, not re-implement, path resolution."""
    for name in ("openrouter_codex.sh", "nvidia_codex.sh"):
        lib = (ROOT_DIR / "lib" / name).read_text(encoding="utf-8")
        assert 'source "$ACC_LIB_DIR/repo_paths.sh"' in lib, name
        assert "acc_project_env_file" in lib, name
        # The old fallback baked whichever checkout ran the installer.
        assert 'printf \'%s\\n\' "$ACC_DIR/.env"' not in lib, name


def test_standalone_installer_sources_shared_library():
    """Standalone setup should source lib/codex_agent_tracker.sh and call its setup function.

    Parameters: none.
    Returns: None.
    """
    print(f"parameters=none")
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert 'source "$SCRIPT_DIR/lib/codex_agent_tracker.sh"' in source
    assert "configure_codex_agent_tracker" in components
    assert "bash install.sh --default" in (ROOT_DIR / "README.md").read_text(encoding="utf-8")
    print(None)


def test_standalone_framework_uses_packaged_support():
    """Require shared offline support at the installer boundary.

    Parameters: none.
    Returns: None.
    """
    print('parameters=none')
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert '.installer-support/bootstrap.sh' in source
    assert 'raw.githubusercontent.com/mikaeltorni/linux_installation_scripts_functions' not in source
    assert 'GIT_TERMINAL_PROMPT=0 git clone' not in source
    print(None)


def test_standalone_installer_sources_lmstudio_defaults():
    """Standalone setup still sources ACC-owned LM Studio / Qwen Codex defaults."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    assert 'source "$SCRIPT_DIR/configs/lmstudio/defaults.sh"' in source


def test_agent_installers_are_owned_by_standalone_repository():
    """ACC should not implement global Codex, Claude, or plugin installation."""
    codex_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    claude_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(
        encoding="utf-8"
    )
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    assert "install_codex_cli()" not in codex_source
    assert "install_claude_code()" not in claude_source
    assert "install_codex_claude_setup_dependency" in installer
    assert "linux_codex_claude_code_setup.git" in installer


def test_standalone_installer_defines_qwen_codex_helper_deps():
    """qwen_codex.sh depends on need_cmd/toml_string_array.

    need_cmd is now provided by the shared framework helpers (loaded via
    isc_load_helpers); toml_string_array remains repo-specific.
    """
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "isc_load_helpers" in source
    assert "toml_string_array()" in source
    # The qwen hook refreshes tracking wrappers only; runtime provisioning is CLI-owned.
    assert "setup_qwen_notify_hook" in components


def test_qwen_component_refreshes_tracking_without_runtime_provisioning():
    """qwen_notify_hook should refresh tracking wrappers only when the CLI home exists."""
    qwen_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")

    assert "setup_qwen_notify_hook()" in qwen_source
    setup_body = qwen_source.split("setup_qwen_notify_hook()", 1)[1].split("\n}", 1)[0]
    assert "install_qwen_codex_cli" not in setup_body
    assert "refresh_qwen_notify_hook" in setup_body
    assert "linux_codex_claude_code_setup" in setup_body
