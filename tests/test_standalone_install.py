#!/usr/bin/env python3
"""Tests for standalone Agent Command Center installation assets.

Components:
  - test_configure_installs_programming_prompt_module(): Verifies installer
    library copies the explicit prompt lifecycle helper next to the tracker.
  - test_standalone_installer_sources_shared_library(): Verifies standalone
    setup reuses the shared configuration helper instead of duplicating logic.

Usage:
  python3 tests/test_standalone_install.py
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent


def _sibling_checkout(name: str, marker: str) -> Path | None:
    """Find a real sibling checkout while skipping nested worktree group dirs."""
    override = os.environ.get(f"ACC_TEST_{name.upper()}_DIR")
    if override:
        candidate = Path(override)
        if (candidate / marker).is_file():
            return candidate
    for parent in ROOT_DIR.parents:
        candidate = parent / name
        if (candidate / marker).is_file():
            return candidate
    return None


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


def _python_modules_installed_by_tracker_config(source: str) -> set[str]:
    """Return Python module names copied beside the installed tracker.

    Parameters: source - tracker installer text.
    Returns: imported or executable Python module names installed for the tracker.
    """
    print(f"source={source}")
    copied = set(
        re.findall(
            r'(?:install -D -m (?:0644|0755)|install_acc_entrypoint) '
            r'"\$scripts_source/([^"]+)\.py" "\$bin_dir/[^"]+\.py"',
            source,
        )
    )
    if 'install -D -m 0755 "$scripts_source/codex-agent-tracker"' in source:
        copied.add("codex-agent-tracker")
    print(copied)
    return copied


def _local_imports(path: Path, local_modules: set[str]) -> set[str]:
    """Return project-local module imports used by ``path``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports: set[str] = set()
    for node in ast.walk(tree):
        module = ""
        if isinstance(node, ast.Import):
            candidates = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            candidates = [node.module]
        else:
            continue
        for candidate in candidates:
            parts = candidate.split(".")
            module = parts[1] if parts[0] == "scripts" and len(parts) > 1 else parts[0]
            if module in local_modules:
                imports.add(module)
    return imports


def test_configure_installs_programming_prompt_module():
    """configure_codex_agent_tracker should install the lifecycle helper."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "programming_prompts.py" in source
    assert "agent_command_center_activation.py" in source
    assert "acc_logging_utils.py" in source
    assert "install -D -m 0644" in source


def test_configure_installs_claude_auth_token_helper():
    """The private Claude token helper is part of every ACC installation."""
    tracker_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone_source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    helper = ROOT_DIR / "scripts" / "claude-auth-token"

    assert "claude-auth-token" in tracker_source
    assert "claude-auth-token" in standalone_source
    assert helper.is_file()
    helper_source = helper.read_text(encoding="utf-8")
    assert "chmod 600" in helper_source
    assert "read -r -s token" in helper_source


def test_tracker_env_file_writes_are_chmod_600() -> None:
    """Env-file writes via tee in lib/ must be followed by chmod 600 (owner-only)."""
    tracker = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    sessions = (ROOT_DIR / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert 'tee "$env_file"' in tracker
    assert 'chmod 600 "$env_file"' in tracker
    assert 'tee -a "$env_file"' in sessions or 'tee "$env_file"' in sessions
    assert 'chmod 600 "$env_file"' in sessions


def test_configure_installs_tracker_project_context_module():
    """configure_codex_agent_tracker should install tracker project helpers."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "tracker_project_context.py" in source


def test_prompt_history_reader_is_copied_by_both_install_paths():
    """Installed dispatchers need the provider transcript reader beside them."""
    shared = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    for module in (
        "session_prompt_history.py",
        "session_prompt_images.py",
        "session_prompt_antigravity.py",
        "session_prompt_media.py",
        "session_prompt_opencode.py",
        "session_prompt_text.py",
    ):
        assert f'$scripts_source/{module}" "$bin_dir/{module}' in shared, module
        assert f'$SCRIPT_DIR/scripts/{module}" "$bin_dir/{module}' in standalone, module


def test_configure_installs_acc_project_environment_helper():
    """Fresh ACC shells should receive the current-project environment helper."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "acc_project_env.sh" in source
    assert 'export ACC_PROJECT_ENV_HELPER=' in source
    assert 'export ACC_PROJECT_SHORTCUTS_FILE=' in source
    assert "acc_update_project_env" in source
    assert "acc_install_project_env_prompt_hook" in source


def test_configure_installs_workspace_monitor_runtime_dependencies():
    """Fresh installs must provide the X11 and D-Bus monitor routing tools.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert (
        "apt_install tmux \\\n"
        "    ffmpeg xdotool libglib2.0-bin libxinerama1 xclip libnotify-bin "
        "wl-clipboard zenity" in source
    )
    print(None)


def test_configure_installs_tracker_phrase_automation_module():
    """configure_codex_agent_tracker should install phrase_automation helpers."""
    tracker_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone_source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert "tracker_phrase_automation.py" in tracker_source
    assert "tracker_phrase_automation.py" in standalone_source


def test_configure_installs_agent_note_tags_module():
    """The tags titlebar box module is copied beside the outline helper."""
    tracker_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    standalone_source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert "agent_note_tags.py" in tracker_source
    assert "agent_note_tags.py" in standalone_source


def test_configure_no_longer_installs_summarizer_modules():
    """The OpenRouter summarizer moved to linux_kitty_terminal_description.

    The tracker now consumes it through the ``kitty-terminal-description`` CLI,
    so its installer must not copy a local summarizer/cache module any more.
    """
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "openrouter_summary_cache.py" not in source
    assert "openrouter_summarizer.py" not in source


def test_tracker_installs_all_project_local_python_imports():
    """Installed tracker modules should include their project-local imports."""
    scripts_dir = ROOT_DIR / "scripts"
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    installed_modules = _python_modules_installed_by_tracker_config(source)
    local_modules = {path.stem for path in scripts_dir.glob("*.py")}

    checked_modules = installed_modules | {"codex-agent-tracker"}
    missing: dict[str, list[str]] = {}
    for module in sorted(checked_modules):
        path = scripts_dir / module if module == "codex-agent-tracker" else scripts_dir / f"{module}.py"
        for dependency in _local_imports(path, local_modules):
            if dependency not in installed_modules:
                missing.setdefault(module, []).append(dependency)

    assert missing == {}


def test_configure_links_standalone_kitty_title_repository():
    """ACC should integrate with linux_kitty_terminal_description when present."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")

    assert "install_kitty_terminal_description_integration" in source
    assert "linux_kitty_terminal_description" in source
    # ACC hands its source .env to the Kitty installer, which owns extracting
    # OPENROUTER_API_KEY into its own env file.
    assert "KITTY_TERMINAL_DESCRIPTION_SOURCE_ENV" in source
    assert "linux_kitty_terminal_description" in readme
    # The Kitty installer is component-aware; delegate with --default so it never
    # drops into its interactive submenu on the inherited TTY and hangs the run.
    assert 'bash "$repo_dir/install.sh" --default' in source
    # It resolves its target user from SUDO_USER, so it must inherit the master's
    # sudo (plain bash). run_as_target's `sudo -u` would reset SUDO_USER to root
    # and install into /root.
    assert 'run_as_target env KITTY_TERMINAL_DESCRIPTION_SOURCE_ENV' not in source
    assert 'run_as_target bash "$repo_dir/install.sh"' not in source
    # The key file is resolved through the primary checkout so an installer run
    # from a task worktree never hands over a path that disappears with it.
    assert "acc_project_env_file" in source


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


def test_configure_does_not_install_agents_merge_automation():
    """Installer output must not reference the removed AGENTS.md merge script."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "activate_agent_instructions.sh" not in source
    assert "AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT" not in source


def test_configure_does_not_install_bundled_skills():
    """Skill installation belongs to linux_codex_claude_code_setup."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "install_agent_command_center_skills" not in source
    assert "$TARGET_HOME/programming_prompts/skills/commit/SKILL.md" not in source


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


def test_standalone_installer_refreshes_tracker_before_delegated_setup():
    """Verify reinstalls update tracker imports before delegated Codex setup.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    main_index = installer.index("main() {")
    preinstall_call = installer.index("preinstall_agent_command_center_runtime", main_index)
    component_call = installer.index('_isc_apply_plan "$ISC_ARGUMENT_ORIGIN"', main_index)

    assert preinstall_call < component_call
    assert "$SCRIPT_DIR/scripts/codex-agent-tracker" in installer
    assert "$SCRIPT_DIR/scripts/acc_logging_utils.py" in installer
    assert "$bin_dir/acc_logging_utils.py" in installer
    print(None)


def test_standalone_installer_rebuilds_installed_generated_tracker_runtime():
    """Verify a normal reinstall refreshes generated tracker files.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    main_index = installer.index("main() {")
    component_call = installer.index('_isc_apply_plan "$ISC_ARGUMENT_ORIGIN"', main_index)
    refresh_call = installer.index(
        "refresh_installed_agent_tracker_runtime", component_call
    )

    assert component_call < refresh_call
    assert "ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=1" in (
        ROOT_DIR / "lib" / "codex_agent_tracker.sh"
    ).read_text(encoding="utf-8")
    print(None)


def test_standalone_installer_refreshes_installed_provider_wrappers():
    """Verify reinstalls deploy wrapper-template changes with existing receipts.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    main_index = installer.index("main() {")
    component_call = installer.index('_isc_apply_plan "$ISC_ARGUMENT_ORIGIN"', main_index)
    wrapper_refresh = installer.index(
        "refresh_installed_agent_wrappers", component_call
    )

    assert component_call < wrapper_refresh
    print(None)


def test_wrapper_refresh_rebuilds_present_launchers_without_resurrecting_removed_ones(
    tmp_path,
):
    """Post-selection reconciliation updates only wrappers still installed."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(installer, "refresh_installed_agent_wrappers")
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    for name in ("codex", "qwen-local", "nvidia"):
        path = bin_dir / name
        path.write_text("installed\n", encoding="utf-8")
        path.chmod(0o755)
    script = f"""
set -euo pipefail
TARGET_HOME="{tmp_path}"
QWEN_CODEX_LAUNCHER_COMMAND=qwen-local
OPENROUTER_CODEX_LAUNCHER_COMMAND=openrouter
NVIDIA_CODEX_LAUNCHER_COMMAND=nvidia
msg() {{ :; }}
detect_codex_wrapper() {{ [ -x "$TARGET_HOME/.local/bin/codex" ]; }}
detect_grok_wrapper() {{ [ -x "$TARGET_HOME/.local/bin/grok" ]; }}
install_tracking_codex_wrapper() {{ echo codex >> "$TARGET_HOME/calls"; }}
install_tracking_grok_wrapper() {{ echo grok >> "$TARGET_HOME/calls"; }}
setup_qwen_notify_hook() {{ echo qwen >> "$TARGET_HOME/calls"; }}
setup_openrouter_notify_hook() {{ echo openrouter >> "$TARGET_HOME/calls"; }}
setup_nvidia_notify_hook() {{ echo nvidia >> "$TARGET_HOME/calls"; }}
{func}
refresh_installed_agent_wrappers
"""
    subprocess.run(["bash", "-c", script], check=True)

    assert (tmp_path / "calls").read_text().splitlines() == [
        "codex",
        "qwen",
        "nvidia",
    ]


def test_generated_tracker_refresh_uses_real_install_markers(tmp_path):
    """Only an installed tracker is refreshed; leftover shared state is ignored."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(
        installer, "refresh_installed_agent_tracker_runtime"
    )
    script = f"""
set -euo pipefail
TARGET_HOME="{tmp_path}"
CODEX_AGENT_TRACKER_SERVICE_NAME="codex-agent-tracker-tmux.service"
AGENT_COMMAND_CENTER_SERVICE_NAME="agent-command-center-tmux.service"
ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=0
msg() {{ :; }}
configure_codex_agent_tracker() {{
  echo refresh >> "$TARGET_HOME/calls"
  ACC_TRACKER_RUNTIME_CONFIGURED_THIS_RUN=1
}}
{func}
mkdir -p "$TARGET_HOME/.config/codex-agent-tracker"
touch "$TARGET_HOME/.config/codex-agent-tracker/sibling-state.json"
refresh_installed_agent_tracker_runtime
touch "$TARGET_HOME/.config/codex-agent-tracker/env"
refresh_installed_agent_tracker_runtime
refresh_installed_agent_tracker_runtime
"""
    subprocess.run(["bash", "-c", script], check=True)

    assert (tmp_path / "calls").read_text().splitlines() == ["refresh"]


def test_programming_prompts_are_not_installed_during_standalone_preflight():
    """The explicit ``acc pp`` command, not installation, owns prompt files."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    codex_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    assert "skill-general-programming-guidelines" in installer
    assert "scripts/install_programming_plugins.sh" not in installer
    assert "install_programming_plugins_into_codex_home" not in installer
    assert "install_programming_plugins_into_codex_home" not in codex_source


def test_installer_postflight_configures_baseline_programming_skills():
    """Provider refreshes establish the baseline without clearing selections."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "acc_configure_programming_prompts" in components
    assert '"$command_path" pp enable --both --skill "$default_skills"' in components
    assert "ACC_PP_DEFAULT_SKILLS" in components
    assert "pp disable --skill general-programming-guidelines" in components
    assert "acc_configure_programming_prompts || return 1" in components


def test_installer_baseline_includes_evaluation_verified_skills():
    """Both installer layers default to the positively evaluated real V2 policies.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import subprocess

    expected = (
        "v2:commits,v2:worktree,v2:workflow,v2:docs,v2:testing,"
        "v2:srp,v2:commenting,v2:logging,v2:debug"
    )
    assert "logging-vague" not in expected
    assert "v2:debug_logs" not in expected
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    assignment = next(line for line in installer.splitlines()
                      if line.startswith("ACC_PP_DEFAULT_SKILLS="))
    for override in ("", "v2:workflow"):
        script = 'unset ACC_PP_DEFAULT_SKILLS\n'
        if override:
            script += f'ACC_PP_DEFAULT_SKILLS={override}\n'
        script += assignment + '\nprintf "%s" "$ACC_PP_DEFAULT_SKILLS"'
        result = subprocess.run(["bash", "-c", script], check=True,
                                capture_output=True, text=True)
        assert result.stdout == (override or expected)
    components = (ROOT_DIR / "installer/components.sh").read_text()
    assert f"ACC_PP_DEFAULT_SKILLS:-{expected}" in components
    assert "pp enable --both --skill" in components
    print(None)


def test_workflow_overlay_reader_is_installed_with_the_outline_helper():
    """The installed X11 helper must retain its project-local plan reader."""
    source = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text()
    assert '"$scripts_source/agent_workflow_status.py" "$bin_dir/agent_workflow_status.py"' in source
    assert '"$scripts_source/kitty_outline_helper.py" "$bin_dir/kitty_outline_helper.py"' in source


def test_all_isolated_harnesses_leave_prompt_lifecycle_to_acc_pp():
    """Provider refreshes must not silently re-enable programming prompts."""
    for name in ("openrouter_codex.sh", "nvidia_codex.sh"):
        source = (ROOT_DIR / "lib" / name).read_text(encoding="utf-8")
        assert "install_programming_plugins_into_codex_home" not in source


def test_acc_preflight_does_not_refresh_programming_prompt_files():
    """The setup dependency remains, but prompt files stay opt-in."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "install_codex_claude_setup_dependency" in components
    assert "install_programming_plugins_into_codex_home" not in components


def test_qwen_refresh_does_not_reinstall_programming_skill():
    """Qwen refreshes must preserve the explicit prompt lifecycle choice."""
    source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    body = source.split("\nrefresh_qwen_notify_hook() {", 1)[1].split(
        "\n}", 1
    )[0]
    assert "QWEN_CODEX_HOME" in body


def test_acc_does_not_install_programming_prompt_skills():
    """Programming skill installation belongs to the standalone dependency."""
    source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")
    assert "install_shared_codex_skills" not in source
    assert "codex_shared_skill_source" not in source


def test_standalone_installer_delegates_lmstudio_serving():
    """LM Studio owns Qwen model installation, which ACC leaves optional by default."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert "install_lmstudio_local_agents" in source
    assert "acc_install_lmstudio" in components
    assert "lm_studio|LM Studio local-agent serving (optional delegated install)|off|" in components
    assert "qwen3_8_27b_model|" in components
    assert "install_qwen3_8_27b_model" in components
    default_preset = json.loads(
        (ROOT_DIR / "installation_configs" / "default.json").read_text(encoding="utf-8")
    )
    assert default_preset["components"]["qwen3_8_27b_model"]["on"] == 0
    component_listing = subprocess.run(
        ["bash", str(ROOT_DIR / "install.sh"), "--list-components"],
        capture_output=True, text=True, check=False,
    )
    assert component_listing.returncode == 0, component_listing.stderr
    qwen_component = next(
        line.split("\t") for line in component_listing.stdout.splitlines()
        if line.startswith("qwen3_8_27b_model\t")
    )
    assert qwen_component[2] == "off"
    setup_root = _sibling_checkout(
        "linux_codex_claude_code_setup", "installer/components.sh"
    )
    assert setup_root is not None, "sibling Codex/Claude setup checkout is required"
    codex_components = (setup_root / "installer" / "components.sh").read_text(encoding="utf-8")
    assert "qwen3_8_27b_model|" not in codex_components
    model_owner = _sibling_checkout(
        "linux_lmstudio_local_agents", "configs/lmstudio/model-profiles.json"
    )
    assert model_owner is not None, "sibling LM Studio owner checkout is required"
    model_catalog = json.loads(
        (model_owner / "configs" / "lmstudio" / "model-profiles.json").read_text(encoding="utf-8")
    )
    qwen_profile = next(profile for profile in model_catalog["profiles"] if profile["id"] == "qwen3.8-27b")
    assert qwen_profile["default_install"] is False
    assert qwen_profile["default_main"] is True
    assert qwen_profile["default_startup"] is False
    assert qwen_profile["load_key"] == "qwen3.8-27b@q3_k_xl"
    # ACC no longer bundles its own LM Studio serving implementation.
    assert 'source "$SCRIPT_DIR/lib/lm_studio.sh"' not in source
    assert "configure_lm_studio_local_agents" not in components


def test_acc_owns_interactive_repeatable_coding_model_configuration():
    """ACC keeps Qwen3.8-27B available as an explicit model opt-in.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "lib" / "codex_wrapper.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    assert "configure_acc_models" in source
    assert "--configure-component models" in source
    assert "LMSTUDIO_ADD_MODELS=qwen3.8-27b" in source
    assert 'p.get("id") == "qwen3.8-27b" and p.get("default_install")' in source
    assert "INSTALLER_AUTH=1 ensure_linked_repository" in source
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
    assert 'bash "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh" "$@"' in source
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
    assert 'run_as_target bash "$LMSTUDIO_LOCAL_AGENTS_DIR/install.sh"' not in source
    assert 'env CODEX_HOMES="$codex_home" bash "$plugins_installer"' not in source
    # TTS is HOME-based and correctly installs via run_as_target (HOME=target).
    assert 'run_as_target bash "$TTS_ANNOUNCEMENTS_DIR/install.sh" --prepare-speech' in source
    print(None)


def test_lmstudio_log_runner_resolves_bin_dir_from_owner():
    """The generated log runner resolves LMSTUDIO_BIN_DIR from the owning repo's
    defaults instead of hardcoding the ~/.lmstudio/bin layout."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "configs/lmstudio/defaults.sh" in source
    assert "LMSTUDIO_BIN_DIR" in source
    assert "${lmstudio_bin_dir}/lms" in source
    # The old hardcoded CLI path inside the generated runner must be gone.
    assert 'lms_cli="$TARGET_HOME/.lmstudio/bin/lms"' not in source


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


def test_codex_wrappers_export_tracker_run_id_for_notify_hooks():
    """Codex and Local wrappers should pass tracker metadata to compatible hooks."""
    codex_source = (ROOT_DIR / "lib" / "codex_wrapper.sh").read_text(encoding="utf-8")
    qwen_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")

    assert 'export CODEX_AGENT_RUN_ID="\\$agent_run_id"' in codex_source
    assert '--voice "\\$CODEX__TTS_VOICE"' in codex_source
    assert '--codex-instance "\\${ACC_CODEX_INSTANCE:-}"' in codex_source
    assert '--project-name "\\${CODEX_AGENT_PROJECT_NAME:-}"' in codex_source
    assert 'export CODEX_AGENT_RUN_ID="\\$agent_run_id"' in qwen_source


def test_generated_wrappers_do_not_start_test_tts_overlay():
    """The generated Local wrapper should not auto-play a test TTS marker."""
    qwen_source = (ROOT_DIR / "lib" / "qwen_codex.sh").read_text(encoding="utf-8")

    assert "test-tts-overlay --codex-home" not in qwen_source
    assert "Finish the current agent tracker record" not in qwen_source


def test_standalone_tts_announcements_installer_is_opt_in():
    """The linked TTS installer must not replace ACC wrappers by default."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert "AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS" in source
    assert 'AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS:-0' in source
    assert "https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements.git" in source
    assert "$TARGET_HOME/projects/linux_codex_claude_code_tts_announcements" in source
    assert 'ensure_linked_repository \\' in source
    assert '"TTS announcements" \\' in source


def test_agent_sessions_is_default_on_component():
    """Agent tmux sessions are a default-on, toggleable installer component."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"agent_sessions|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "agent_sessions"
    assert fields[2] == "on"
    assert fields[3] == "configure_agent_sessions"

    source = (ROOT_DIR / "lib" / "agent_sessions.sh").read_text(encoding="utf-8")
    assert "configure_agent_sessions()" in source
    assert "<Super>s" in source
    assert "tracker_sessions.py" in source
    assert "acc-agent-sessions-restore.service" in source
    assert "AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT" in source


def test_kitty_titles_is_selectable_default_on_component():
    """Kitty prompt-title summarization is its own toggleable, default-on module.

    It is extracted out of the core agent_tracker component so users can opt out
    while keeping a fully working tracker (raw-prompt titles). It clones the
    linked repo on demand, like the TTS and LM Studio components.
    """
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    kitty_entry = next(
        line for line in components.splitlines() if line.strip().startswith('"kitty_titles|')
    )
    fields = kitty_entry.strip().strip('"').split("|")
    assert fields[0] == "kitty_titles"
    assert fields[2] == "on"  # default-on but optional
    assert fields[3] == "configure_kitty_titles"

    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    assert "configure_kitty_titles()" in source
    # Clones the sibling repo on demand so a clean home reproduces the feature.
    assert "KITTY_TERMINAL_DESCRIPTION_REPO_URL" in source
    # The clone goes through the allowlist-gated wrapper when available.
    assert "ensure_fn=ensure_linked_repository" in source
    assert "acc_ensure_linked_repository" in source
    assert '"$ensure_fn" \\' in source
    # The core tracker must no longer hardwire the Kitty installer; it is now a
    # separate component a user can deselect. Extract the core function body
    # (between its own definition and the next function definition) and assert
    # the integration call is absent there.
    core_body = source.split("configure_codex_agent_tracker() {", 1)[1].split(
        "install_kitty_terminal_description_integration() {", 1
    )[0]
    assert 'install_kitty_terminal_description_integration "$acc_dir"' not in core_body


def test_tts_announcements_is_an_optional_acc_component():
    """Expose TTS as an optional component while preserving the opt-in default.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    listing = subprocess.run(["bash", str(ROOT_DIR / "install.sh"), "--list-components"],
                             capture_output=True, text=True, check=False)
    assert listing.returncode == 0, listing.stderr
    entry = next(line for line in listing.stdout.splitlines() if line.startswith("tts_announcements\t"))
    assert entry.split("\t")[2] == "off"
    print(None)


def test_claude_loader_removes_retired_notify_hook():
    """Claude setup should keep AGENTS loading but remove the retired ACC notify hook."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    helper = (ROOT_DIR / "scripts" / "installer_config.py").read_text(encoding="utf-8")

    assert "load_project_agents.py" in source
    assert "acc_logging_utils.py" in source
    assert '"$claude_dir/acc_logging_utils.py"' in source
    assert "installer_config.py" in source
    assert "python3 - <<'PY'" not in source
    assert "legacy_notify_cmd" in helper
    assert "_remove_command(hooks, legacy_notify_cmd)" in helper
    assert "CLAUDE_NOTIFY_SCRIPT" not in source


def test_standalone_installer_retires_numbered_wrappers():
    """Standalone setup should retire numbered Codex and Local wrappers."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    defaults = (ROOT_DIR / "configs" / "lmstudio" / "defaults.sh").read_text(encoding="utf-8")

    assert "retire_numbered_codex_local_wrappers" in source
    assert "generate_api_wrappers.py" not in source
    assert "generate_codex_wrappers.py" not in source
    assert "generate_qwen_wrappers.py" not in source
    assert "QWEN_CODEX_WRAPPER_COUNT" not in source
    assert "CODEX_WRAPPER_COUNT" not in source
    assert "QWEN_CODEX_WRAPPER_COUNT" not in defaults
    # TTS speed/volume defaults are intentionally left unset (commented) so the
    # acc speed/volume commands govern out of the box; an uncommented value would
    # force a fixed install-wide override that shadows them. The tunables are now
    # owned by the agent-tts engine under the ATTS_ namespace.
    assert '\n# ATTS_SPEED="1.5"' in defaults
    assert '\n# ATTS_VOLUME_PERCENT="1000"' in defaults
    assert '\nATTS_VOLUME_PERCENT=' not in defaults


def test_shared_installer_generates_tracker_backed_helpers():
    """Shared setup should install launcher helpers through agent-command-center."""
    tracker_source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(
        encoding="utf-8"
    )

    assert 'acc_front_ends=(ca cx cap cca cla qa ga oa na oca cr ccr clr qr gr nr ocr cra ccra clra qra gra ora nra fr acc cac ccc clac qac gac ocac oac nac)' in tracker_source
    # catN is a first-class front-end again: it switches the persisted Codex
    # login for later bare `codex` runs, so the installer must not delete it.
    assert '"ca${instance_id}" "cx${instance_id}" "cr${instance_id}" "cac${instance_id}" "cat${instance_id}"' in tracker_source
    assert 'rm -f "$bin_dir/cat${instance_id}"' not in tracker_source
    # The generated scripts must NOT freeze a default TTS speed/volume (which
    # would shadow `acc speed` / `acc volume`); they only re-export an ATTS_*
    # override when the operator explicitly set one. The tunables are owned by
    # the agent-tts engine, so the wrappers bake ATTS_ names.
    assert '"${AGENT_COMMAND_CENTER_TTS_SPEED:-1.5}"' not in tracker_source
    assert '"${AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT:-1000}"' not in tracker_source
    assert 'tts_speed_export="export ATTS_SPEED=' in tracker_source
    assert 'tts_volume_export="export ATTS_VOLUME_PERCENT=' in tracker_source
    assert '${tts_speed_export}' in tracker_source
    assert '${tts_volume_export}' in tracker_source
    # The legacy AGENT_COMMAND_CENTER_TTS_* operator override is still honored
    # as a fallback source for the baked value.
    assert "AGENT_COMMAND_CENTER_TTS_SPEED" in tracker_source
    assert "AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT" in tracker_source
    # The stale legacy-default (125) handling tied to the tracker state dir is
    # gone — the engine owns volume resolution now.
    assert "125" not in tracker_source
    assert "unset AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT" not in tracker_source
    assert 'ACC_RUNTIME_ENV_FILE="${config_dir}/env"' in tracker_source
    assert '. "\\$ACC_RUNTIME_ENV_FILE" >/dev/null || true' in tracker_source
    assert "codex-agents-speed() {" in tracker_source
    assert "codex-agents-volume() {" in tracker_source
    assert "ca|cx|cap|cca|cla|qa|ga|oa|na|oca)" in tracker_source
    assert "cr|ccr|nr|ocr)" in tracker_source
    assert "cr|ccr|gr)" not in tracker_source
    assert 'exec "$command_center_script" "\\$cmd" "\\$@"' in tracker_source


def test_shared_installer_delegates_kitty_remote_control():
    """ACC must not edit kitty.conf itself; the Kitty repo owns remote control."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    # The allow_remote_control / kitty.conf write moved to
    # linux_kitty_terminal_description's installer.
    assert "allow_remote_control" not in source
    assert 'kitty_config_file="$kitty_config_dir/kitty.conf"' not in source
    assert "install_kitty_terminal_description_integration" in source


def test_standalone_installer_registers_git_identity_component():
    """ACC should source the git identity lib and offer it as a component."""
    source = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    lib = (ROOT_DIR / "lib" / "git_identity.sh").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")

    assert 'source "$SCRIPT_DIR/lib/git_identity.sh"' in source
    assert "git_identity|" in components
    assert "configure_git_identity" in components
    assert "configure_git_identity()" in lib
    # Identity must come only from the public global git config, never auth creds.
    assert "git config --global --get user.name" in lib
    assert "core.hooksPath" in lib
    assert "| `git_identity` |" in readme


def test_pxpipe_proxy_is_optional_tweaks_component_with_package_detection():
    """pxpipe should be optional, grouped under Tweaks, and detect Node installs."""
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    components = (ROOT_DIR / "installer" / "components.sh").read_text(
        encoding="utf-8"
    )
    pxpipe_lib = (ROOT_DIR / "lib" / "pxpipe_proxy.sh").read_text(encoding="utf-8")
    helper = (ROOT_DIR / "scripts" / "acc-pxpipe-proxy").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")

    entry = next(
        line for line in components.splitlines() if line.strip().startswith('"pxpipe_proxy|')
    )
    fields = entry.strip().strip('"').split("|")
    assert fields[0] == "pxpipe_proxy"
    assert fields[2] == "off"
    assert fields[3] == "install_pxpipe_proxy"
    assert fields[4] == "detect_pxpipe_proxy"
    assert fields[6] == "Tweaks"
    assert fields[7] == "agent_tracker"
    assert "Fable 5" in fields[1]
    assert 'source "$SCRIPT_DIR/lib/pxpipe_proxy.sh"' in installer
    assert "npm install -g" in pxpipe_lib
    assert "pxpipe-proxy" in pxpipe_lib
    assert "--detect" in pxpipe_lib
    assert "node_modules/pxpipe-proxy/package.json" in helper
    assert "_npx" in helper
    assert "Fable 5" in readme


def test_pxpipe_runtime_is_installed_and_enabled_for_manual_package_activation():
    """Detected manual packages should install and boot-enable the proxy service."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    pxpipe_lib = (ROOT_DIR / "lib" / "pxpipe_proxy.sh").read_text(encoding="utf-8")

    assert "configure_pxpipe_proxy_runtime" in source
    assert "acc-pxpipe-proxy" in pxpipe_lib
    assert "pxpipe-proxy.service" in pxpipe_lib
    assert 'systemctl --user enable --now "$PXPIPE_SERVICE_NAME"' in pxpipe_lib
    assert 'systemctl --user disable --now "$PXPIPE_SERVICE_NAME"' in pxpipe_lib


def test_command_center_service_keeps_tmux_session_alive():
    """Command-center service should keep a live monitor session instead of exiting once."""
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "start_agent_command_center_session() {" in source
    assert 'runner_lock="\\${CODEX_AGENT_TRACKER_STATE_DIR}/tmux-runner.lock"' in source
    assert "flock -n 9" in source
    assert "trap stop_agent_command_center_runner TERM INT" in source
    assert 'kill "\\$sleep_pid" 2>/dev/null || true' in source
    assert "while true; do" in source
    assert 'sleep "\\${AGENT_COMMAND_CENTER_TMUX_KEEPALIVE_SECONDS:-10}" 9>&- &' in source
    assert 'wait "\\$sleep_pid" || true' in source
    assert "Type=simple" in source
    assert "Restart=always" in source
    assert "KillMode=process" in source
    assert "RemainAfterExit=yes" not in source


def test_command_center_runner_reloads_monitor_after_restart():
    """A restarted runner reloads the monitor through preservation.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    source = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")

    assert "reload_agent_command_center_monitor() {" in source
    assert (
        'start_recorded_monitor() {' in source
    ), "the monitor window must be respawned so it re-imports installed modules"
    assert "monitor_reloaded=0" in source
    assert "monitor_reloaded=1" in source
    assert "monitor_started_now=" in source, "a freshly started monitor must not be respawned"

    print(None)

def test_harness_refresh_is_ordered_before_the_monitor_on_boot():
    """Login refresh must rebuild generated harnesses before tmux imports them."""
    tracker = (ROOT_DIR / "lib" / "codex_agent_tracker.sh").read_text(encoding="utf-8")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")

    assert 'AGENT_COMMAND_CENTER_HARNESS_REFRESH_SERVICE_NAME' in installer
    assert '--refresh-harnesses' in installer
    assert 'preinstall_agent_command_center_runtime' in installer
    assert 'refresh_installed_agent_wrappers' in installer
    assert 'refresh_installed_agent_tracker_runtime' in installer
    assert 'ExecStart=/bin/bash ${acc_dir}/scripts/install_standalone.sh --refresh-harnesses' in tracker
    assert 'Before=${AGENT_COMMAND_CENTER_SERVICE_NAME}' in tracker
    assert 'ACC_SKIP_SERVICE_START-0' in tracker


def test_login_refresh_skips_native_provider_builds(tmp_path):
    """Keep login refresh independent of native provider builds.

    Parameters: tmp_path - isolated home and marker directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    definitions = "\n".join(
        _extract_bash_function(installer, name)
        for name in ("refresh_installed_agent_wrappers", "refresh_harnesses_from_source")
    )
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
SCRIPT_DIR="$2"
mkdir -p "$TARGET_HOME/.local/bin"
touch "$TARGET_HOME/.local/bin/nvidia"
chmod +x "$TARGET_HOME/.local/bin/nvidia"
msg() { :; }
detect_codex_wrapper() { return 1; }
detect_grok_wrapper() { return 1; }
detect_broken_generated_launcher() { return 1; }
detect_agent_sessions() { return 1; }
preinstall_agent_command_center_runtime() { echo dispatcher >> "$TARGET_HOME/calls"; }
refresh_installed_agent_tracker_runtime() { echo tracker >> "$TARGET_HOME/calls"; }
refresh_installed_afk_indicator() { :; }
setup_nvidia_notify_hook() { echo native-setup >> "$TARGET_HOME/calls"; }
refresh_nvidia_notify_hook() { echo nvidia-config >> "$TARGET_HOME/calls"; }
'''
    script = shell + definitions + r'''
refresh_harnesses_from_source
test "${ACC_HARNESS_REFRESH_ONLY-unset}" = unset
test "${ACC_SKIP_SERVICE_START-unset}" = unset
echo explicit >> "$TARGET_HOME/calls"
refresh_installed_agent_wrappers
rm "$TARGET_HOME/.local/bin/nvidia"
echo absent >> "$TARGET_HOME/calls"
refresh_harnesses_from_source
'''
    proc = subprocess.run(
        ["bash", "-c", script, "refresh-probe", str(tmp_path), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines() == [
        "dispatcher", "nvidia-config", "tracker", "explicit", "native-setup",
        "absent", "dispatcher", "tracker",
    ]
    print(None)


def test_installer_refreshes_only_existing_afk_indicators(tmp_path):
    """Keep installed AFK code current on reinstall and before graphical startup.

    Parameters: tmp_path - isolated homes and service command records.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    definitions = "\n".join(
        _extract_bash_function(installer, name)
        for name in ("main", "refresh_harnesses_from_source")
    )
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
source "$SCRIPT_DIR/lib/afk_indicator.sh"
ISC_ARGUMENT_MODE=select
ISC_ARGUMENT_ORIGIN=strict
ISC_ARGUMENT_IDS=()
ISC_ARGUMENT_CONFIG=
ISC_ARGUMENT_AUTH=0
source "$SCRIPT_DIR/.installer-support/component_runtime.sh"
# Execute only target-home filesystem and mocked service calls.
# Parameters: command and its arguments. Returns: command status.
run_as_target() { printf 'arguments=%s\n' "$*" >&2; local status=0; "$@" || status=$?; printf '%s\n' "$status" >&2; return "$status"; }
# Record the service action without touching the actual systemd instance.
# Parameters: service command arguments. Returns: zero.
systemctl() { printf 'arguments=%s\n' "$*" >&2; printf '%s\n' "$*" >> "$TARGET_HOME/service-calls"; printf '0\n' >&2; return 0; }
# Replace unrelated installer components with a successful no-op.
# Parameters: received installer arguments. Returns: zero.
skip() { printf 'arguments=%s\n0\n' "$*" >&2; return 0; }
for stub in msg apt_install install_window_selection_indicator_dependency preinstall_agent_command_center_runtime \
    install_tts_announcements _isc_apply_plan refresh_installed_agent_wrappers \
    refresh_installed_agent_tracker_runtime; do
  alias "$stub=skip"
done
shopt -s expand_aliases
ISC_COMPONENTS=('agent_tracker|Tracker|on|skip')
'''
    renderer = (ROOT_DIR / "scripts/acc_afk_indicator.py").read_bytes()
    helper = ROOT_DIR / "scripts/afk_windows.py"
    cases = (
        ("main", "stale", True, True),
        ("main", "missing_helper", True, True),
        ("main", None, True, True),
        ("main", "current", True, False),
        ("main", None, False, False),
        ("refresh_harnesses_from_source", "stale", True, False),
        ("refresh_harnesses_from_source", None, False, False),
    )
    for index, (entry, initial, installed, restart) in enumerate(cases):
        target = tmp_path / str(index)
        program = target / ".local/bin/acc-afk-indicator"
        unit = target / ".config/systemd/user/acc-afk-indicator.service"
        target.mkdir()
        if installed:
            unit.parent.mkdir(parents=True)
            unit.write_text("custom service configuration\n")
        if initial:
            program.parent.mkdir(parents=True)
            program.write_bytes(renderer if initial != "stale" else b"old renderer")
            if initial == "current":
                (program.parent / helper.name).write_bytes(helper.read_bytes())
            program.chmod(0o755)
        before = program.stat().st_mtime_ns if program.exists() else None
        command = shell + definitions + f"\n{entry}\n"
        result = subprocess.run(
            ["bash", "-c", command, "afk-refresh", str(target), str(ROOT_DIR)],
            capture_output=True, text=True, check=False,
        )
        case = (entry, initial, installed)
        assert result.returncode == 0, (case, result.stderr)
        assert program.exists() == installed, case
        assert unit.exists() == installed, case
        if installed:
            assert program.read_bytes() == renderer, case
            assert (program.parent / helper.name).is_file(), case
            assert (program.parent / helper.name).read_bytes() == helper.read_bytes(), case
            assert os.access(program, os.X_OK), case
            assert unit.read_text() == "custom service configuration\n", case
        if initial == "current":
            assert program.stat().st_mtime_ns == before, case
        calls = target / "service-calls"
        assert calls.exists() == restart, case
        if restart:
            assert calls.read_text().splitlines() == [
                "--user try-restart acc-afk-indicator.service",
            ], case
    print(None)


def test_graphify_component_keeps_claude_and_removes_codex_registration(tmp_path):
    """Graphify stays on Claude; leftover Codex/shared-agents/other platforms are removed."""
    components = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(encoding="utf-8")
    lib = (ROOT_DIR / "lib" / "graphify.sh").read_text(encoding="utf-8")
    readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")

    line = next(
        line for line in components.splitlines() if line.strip().startswith('"graphify|')
    )
    fields = line.strip().strip('"').split("|")
    assert fields[0] == "graphify"
    assert fields[2] == "on", "graphify must install by default on every run"
    assert fields[3] == "install_graphify"
    assert fields[4] == "detect_graphify"
    assert fields[5] == "uninstall_graphify"

    assert 'source "$SCRIPT_DIR/lib/graphify.sh"' in installer
    assert "install_graphify()" in lib
    assert "detect_graphify()" in lib
    assert "uninstall_graphify()" in lib
    # CLI install goes through uv with an exact PyPI pin, matching the repo's
    # Python supply-chain policy. --upgrade is opt-in only (GRAPHIFY_UPGRADE=1).
    # The pin is a plain constant and any set GRAPHIFY_PACKAGE != pin fails closed.
    assert 'GRAPHIFY_PACKAGE_PIN="graphifyy==0.9.124"' in lib
    assert 'GRAPHIFY_PACKAGE="${GRAPHIFY_PACKAGE-$GRAPHIFY_PACKAGE_PIN}"' in lib
    assert "_graphify_require_pinned_package" in lib
    assert "uv tool install" in lib
    assert 'uv tool install ${upgrade_args[@]+"${upgrade_args[@]}"} "$GRAPHIFY_PACKAGE"' in lib
    assert '"$GRAPHIFY_UPGRADE" = "1"' in lib
    assert "uv --version" in lib
    assert "run_as_target command -v uv" not in lib
    # Claude Code is the only remaining registration target.
    assert "GRAPHIFY_PLATFORM_MARKERS" not in lib
    assert "install --platform claude" in lib
    assert "install --platform \"$platform\"" not in lib
    assert '"codex|' not in lib
    assert '"cursor|' not in lib
    assert '"agents|' not in lib
    for platform in ("gemini", "opencode", "aider", "copilot", "kimi", "amp"):
        assert f'"{platform}|' not in lib, f"must not register leftover platform: {platform}"
    assert "remove_graphify_non_claude_registration()" in lib
    assert "GRAPHIFY_LEFTOVER_PATHS" in lib
    assert ".agents/skills/graphify" in lib
    assert ".codex/skills/graphify" in lib
    assert ".opencode/plugins/graphify.js" in lib
    install_fn = _extract_bash_function(lib, "install_graphify")
    assert "remove_graphify_non_claude_registration" in install_fn
    assert "register_graphify_platforms" in install_fn
    register_fn = _extract_bash_function(lib, "register_graphify_platforms")
    assert "install --platform claude" in register_fn
    assert "GRAPHIFY_PLATFORM_MARKERS" not in register_fn
    # Always-on confirmation surface: the global Claude PreToolUse hook-guard.
    assert "hook-guard search" in lib
    assert "hook-guard read" in lib
    assert "| `graphify` |" in readme
    assert "graphify hook-guard" in readme, "README must document how to confirm it is on"
    assert "supported AI coding CLIs" not in readme
    assert "Claude Code is always registered; Gemini CLI" not in readme

    claude_skill = tmp_path / ".claude" / "skills" / "graphify"
    claude_skill.mkdir(parents=True)
    (claude_skill / "SKILL.md").write_text("keep Claude registration\n", encoding="utf-8")
    settings = tmp_path / ".claude" / "settings.json"
    settings.write_text('{"hooks": {}}\n', encoding="utf-8")

    leftover_dirs = {
        "codex": tmp_path / ".codex" / "skills" / "graphify",
        "agents": tmp_path / ".agents" / "skills" / "graphify",
        "gemini": tmp_path / ".gemini" / "skills" / "graphify",
        "cursor_skill": tmp_path / ".cursor" / "skills" / "graphify",
    }
    for path in leftover_dirs.values():
        path.mkdir(parents=True)
        (path / "SKILL.md").write_text(f"legacy {path}\n", encoding="utf-8")
    cursor_rules_dir = tmp_path / ".cursor" / "rules"
    cursor_rules_dir.mkdir(parents=True)
    cursor_rule = cursor_rules_dir / "graphify.mdc"
    cursor_rule.write_text("legacy Cursor rule\n", encoding="utf-8")
    (cursor_rules_dir / "other.mdc").write_text("keep me\n", encoding="utf-8")
    sibling_agents_skill = tmp_path / ".agents" / "skills" / "commit"
    sibling_agents_skill.mkdir(parents=True)
    (sibling_agents_skill / "SKILL.md").write_text("keep sibling\n", encoding="utf-8")
    opencode_plugin = tmp_path / ".opencode" / "plugins" / "graphify.js"
    opencode_plugin.parent.mkdir(parents=True)
    opencode_plugin.write_text("legacy plugin\n", encoding="utf-8")

    invocations = tmp_path / "graphify-invocations.log"
    shell = f"""
set -euo pipefail
TARGET_HOME={str(tmp_path)!r}
TARGET_USER=test-user
run_as_target() {{ "$@"; }}
msg() {{ printf '%s\\n' "$*" >&2; }}
_isc_clear_receipt() {{ :; }}
source {str(ROOT_DIR / 'lib' / 'graphify.sh')!r}
install_graphify_cli() {{
  mkdir -p "$TARGET_HOME/.local/bin"
  cat > "$TARGET_HOME/.local/bin/graphify" <<'EOF'
#!/usr/bin/env bash
printf '%s\\n' "$*" >> {str(invocations)!r}
if [ "${{1:-}}" = "install" ] && [ "${{2:-}}" = "--platform" ] && [ "${{3:-}}" = "claude" ]; then
  mkdir -p "$HOME/.claude/skills/graphify"
  exit 0
fi
mkdir -p "$HOME/.graphify-unexpected/$3"
exit 0
EOF
  chmod +x "$TARGET_HOME/.local/bin/graphify"
}}
install_graphify
"""
    completed = subprocess.run(
        ["bash", "-c", shell], check=True, capture_output=True, text=True
    )
    assert "Removing leftover graphify registration" in completed.stderr
    assert leftover_dirs["codex"].exists() is False
    assert leftover_dirs["agents"].exists() is False
    assert leftover_dirs["gemini"].exists() is False
    assert leftover_dirs["cursor_skill"].exists() is False
    assert cursor_rule.exists() is False
    assert opencode_plugin.exists() is False
    assert not (tmp_path / ".graphify-unexpected").exists()
    assert (claude_skill / "SKILL.md").read_text(encoding="utf-8") == "keep Claude registration\n"
    assert (cursor_rules_dir / "other.mdc").read_text(encoding="utf-8") == "keep me\n"
    assert (sibling_agents_skill / "SKILL.md").read_text(encoding="utf-8") == "keep sibling\n"
    recorded = invocations.read_text(encoding="utf-8").splitlines() if invocations.exists() else []
    assert recorded == ["install --platform claude"]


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


def _extract_bash_function(source: str, name: str) -> str:
    """Return the text of a top-level bash function definition.

    Arguments:
        source: full script text.
        name: function name, defined as ``name() {`` at column 0.
    Returns:
        The function definition, including its closing brace.
    """
    start = source.index(f"{name}() {{")
    end = source.index("\n}\n", start) + len("\n}\n")
    return source[start:end]


def test_dispatcher_is_installed_for_every_selection(tmp_path):
    """Wrappers exec ~/.local/bin/agent-command-center, so it must be core.

    Deselecting the optional ``agent_tracker`` component previously skipped the
    only install of the dispatcher while the provider wrappers still pointed at
    it, leaving broken commands behind.

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f'tmp_path={tmp_path}')
    framework = _sibling_checkout('linux_installation_scripts_functions', 'component_loader.sh')
    assert framework is not None, 'dispatcher installation needs the shared framework fixture'
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(
        installer, "preinstall_agent_command_center_runtime"
    )
    tracker_lib = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    script = f"""
set -euo pipefail
TARGET_HOME="{tmp_path}"
SCRIPT_DIR="{ROOT_DIR}"
CODEX_AGENT_TRACKER_COMMAND="codex-agent-tracker"
ISC_COMPONENT_LIB_DIR="{framework}"
PROGRAMMING_PROMPTS_DIR="{tmp_path / 'unused-prompts'}"
# Keep the token-counter component outside this staged runtime installation.
# Parameters: none. Returns: zero.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n'; }}
# Run the fixture installer. Parameters: command arguments. Returns: command status.
run_as_target() {{ printf 'parameters=%s\\n' "$*" >&2; local status=0; "$@" || status=$?; printf '%s\\n' "$status" >&2; return "$status"; }}
{_extract_bash_function(tracker_lib, "install_acc_entrypoint")}
{func}
preinstall_agent_command_center_runtime
"""
    proc = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
    dispatcher = tmp_path / ".local/bin/agent-command-center"
    assert dispatcher.exists(), "dispatcher missing from the unconditional preinstall"
    profile = tmp_path / ".local/share/agent-command-center/vibe-chrome"
    assert profile.is_dir() and profile.stat().st_mode & 0o777 == 0o700
    assert "acc vibe-login" in proc.stdout
    assert dispatcher.stat().st_mode & 0o111, "dispatcher must be executable"
    environment = {"HOME": str(tmp_path), "PATH": os.defpath}
    help_result = subprocess.run(
        [str(dispatcher), "help"], cwd=tmp_path, env=environment, capture_output=True, text=True,
    )
    assert help_result.returncode == 0, help_result.stderr
    assert "Agent Command Center" in help_result.stdout
    sessions = subprocess.run(
        [str(dispatcher), "sessions", "list"], cwd=tmp_path, env=environment, capture_output=True, text=True,
    )
    assert sessions.returncode == 0, sessions.stderr
    assert not (tmp_path / ".local/bin/pa").exists()
    plugin = tmp_path / ".config/opencode/plugins/acc-opencode-lifecycle.js"
    assert plugin.read_bytes() == (ROOT_DIR / "scripts/acc-opencode-lifecycle.js").read_bytes()
    print(None)


def test_workstation_owner_installs_gtk_and_uses_system_python(tmp_path):
    """Run ACC's default install in a staged home with a foreign Python on PATH.

    Parameters: tmp_path - isolated installation and fake virtual environment.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    framework = _sibling_checkout("linux_installation_scripts_functions", "component_loader.sh")
    assert framework is not None
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text(encoding="utf-8")
    tracker_lib = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text(encoding="utf-8")
    install = f"""
set -euo pipefail
TARGET_USER=test
TARGET_HOME={str(tmp_path)!r}
SCRIPT_DIR={str(ROOT_DIR)!r}
CODEX_AGENT_TRACKER_COMMAND=codex-agent-tracker
ISC_COMPONENT_LIB_DIR={str(framework)!r}
PROGRAMMING_PROMPTS_DIR="$TARGET_HOME/unused-prompts"
# Keep the token-counter component outside this staged runtime installation.
# Parameters: none. Returns: zero.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n'; }}
run_as_target() {{ "$@"; }}
msg() {{ :; }}
apt_install() {{ printf '%s\\n' "$@" >> "$TARGET_HOME/packages"; }}
install_window_selection_indicator_dependency() {{ :; }}
install_tts_announcements() {{ :; }}
# Prepare the staged default plan. Parameters: none. Returns: zero.
isc_plan_install() {{ printf 'parameters=none\\n'; ISC_PLAN_ACTION=install; printf '0\\n'; return 0; }}
# Accept the staged plan. Parameters: $1 - selection origin. Returns: zero for defaults.
_isc_apply_plan() {{ printf 'origin=%s\\n' "$1"; local status=0; [[ "$1" == "derived" ]] || status=$?; printf '%s\\n' "$status"; return "$status"; }}
refresh_installed_agent_wrappers() {{ :; }}
refresh_installed_agent_tracker_runtime() {{ :; }}
refresh_installed_afk_indicator() {{ :; }}
{_extract_bash_function(tracker_lib, "install_acc_entrypoint")}
{_extract_bash_function(installer, "preinstall_agent_command_center_runtime")}
{_extract_bash_function(installer, "main")}
ISC_ARGUMENT_ORIGIN=derived
main
"""
    foreign_bin = tmp_path / "venv/bin"
    foreign_bin.mkdir(parents=True)
    foreign_python = foreign_bin / "python3"
    foreign_python.write_text("#!/bin/sh\nexit 91\n", encoding="utf-8")
    foreign_python.chmod(0o755)
    environment = {"HOME": str(tmp_path), "PATH": f"{foreign_bin}:{os.defpath}"}
    dispatcher = tmp_path / ".local/bin/agent-command-center"
    for _attempt in range(2):
        packages = tmp_path / "packages"
        packages.unlink(missing_ok=True)
        staged = subprocess.run(
            ["bash", "-c", install], env={**environment, "PATH": os.defpath},
            capture_output=True, text=True,
        )
        assert staged.returncode == 0, staged.stderr
        command = subprocess.run(
            [str(dispatcher), "help", "transfer-window"], env=environment,
            capture_output=True, text=True,
        )
        requested = set(packages.read_text(encoding="utf-8").splitlines()) if packages.exists() else set()
        assert (command.returncode, {"python3", "python3-gi", "gir1.2-gtk-3.0"} - requested) == (0, set())
        assert "--title TITLE" in command.stdout
    print(None)


def test_wrapper_dispatcher_dependency_is_not_component_gated():
    """Every wrapper reference to the dispatcher is satisfied unconditionally."""
    referencing = [
        path.name
        for path in sorted((ROOT_DIR / "lib").glob("*.sh"))
        if "/.local/bin/agent-command-center" in path.read_text(encoding="utf-8")
        or "${HOME}/.local/bin/agent-command-center" in path.read_text(encoding="utf-8")
    ]
    assert referencing, "expected wrappers that exec the dispatcher"
    installer = (ROOT_DIR / "scripts" / "install_standalone.sh").read_text(
        encoding="utf-8"
    )
    func = _extract_bash_function(
        installer, "preinstall_agent_command_center_runtime"
    )
    assert '"$bin_dir/agent-command-center"' in func


# Drives the real shared component runtime with the dependency install stubbed,
# recording whether the core ran for a given selection.
_CORE_PROBE = r"""
set -euo pipefail
SCRIPT_DIR="$1"; MARKER="$2"; shift 2
log() { :; }
source "$ISC_FUNCTIONS_DIR/component_loader.sh"
isc_load_helpers
isc_activate_components
source "$SCRIPT_DIR/installer/components.sh"
install_codex_claude_setup_dependency() { echo dependency >> "$MARKER"; }
acc_postflight() { :; }
install_tracking_codex_wrapper() { echo codex_wrapper >> "$MARKER"; }
detect_codex_wrapper() { return 1; }
component_main "$@" >/dev/null 2>&1 || true
"""


def _run_core_probe(tmp_path: Path, *args: str) -> list[str]:
    """Run component_main with stubs and return the entry points it invoked.

    Args:
        tmp_path: pytest temporary directory holding the marker file.
        *args: selection flags forwarded to component_main.

    Returns:
        The stub names recorded, in execution order.
    """
    marker = tmp_path / "marker.txt"
    marker.write_text("")
    functions_dir = _sibling_checkout(
        "linux_installation_scripts_functions", "component_loader.sh"
    )
    if functions_dir is None:
        functions_dir = Path.home() / "projects/linux_installation_scripts_functions"
    subprocess.run(
        ["bash", "-c", _CORE_PROBE, "probe", str(ROOT_DIR), str(marker), *args],
        cwd=ROOT_DIR, text=True, capture_output=True, check=False,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
             "ISC_FUNCTIONS_DIR": str(functions_dir)},
    )
    return marker.read_text().split()


def test_setup_dependency_installs_even_with_no_components_selected(tmp_path):
    """A blank selection must still install the Codex/Claude setup dependency.

    As ISC_PREFLIGHT this only fired in front of the first component that
    actually ran, so deselecting every row produced an ACC install whose
    tracking wrappers had no Codex CLIs to wrap.
    """
    assert _run_core_probe(tmp_path, "--select", "") == ["dependency"]


def test_setup_dependency_installs_before_components(tmp_path):
    """The core dependency must precede the wrappers that build on it."""
    assert _run_core_probe(tmp_path, "--select", "codex_wrapper") == [
        "dependency", "codex_wrapper",
    ]


def test_manifest_uses_the_core_hook_not_the_preflight():
    """The required dependency must not regress to the preflight hook."""
    manifest = (ROOT_DIR / "installer" / "components.sh").read_text(encoding="utf-8")

    assert 'ISC_CORE="acc_core"' in manifest
    assert "ISC_PREFLIGHT=" not in manifest


# Executes the real uninstall_agent_tracker body against a throwaway HOME with
# run_as_target/msg/systemctl stubbed out to plain local operations.
_TRACKER_UNINSTALL_PROBE = r"""
set -euo pipefail
HOME="$1"; TARGET_HOME="$1"
msg() { :; }
log() { :; }
run_as_target() { "$@"; }
systemctl() { :; }
source "$2/lib/lifecycle.sh"
uninstall_agent_tracker
"""


def test_tracker_uninstall_keeps_the_core_tracker_binary(tmp_path):
    """The optional tracker service must not delete core-owned runtime.

    ~/.local/bin/codex-agent-tracker is installed by the always-on core
    (preinstall_agent_command_center_runtime) and is invoked at runtime by the
    codex/grok/qwen/openrouter/nvidia wrappers, which stay installed when only
    the tracker service is removed.
    """
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    tracker = home / ".local/bin/codex-agent-tracker"
    tracker.write_text("#!/bin/sh\n")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert tracker.exists(), "core tracker binary must survive component uninstall"


def test_tracker_uninstall_preserves_unrelated_shared_config(tmp_path):
    """Sibling state in the shared config dir must outlive the tracker."""
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    config_dir = home / ".config/codex-agent-tracker"
    config_dir.mkdir(parents=True)
    (config_dir / "env").write_text("export CODEX_AGENT_TRACKER_TMUX_SESSION=x\n")
    sibling = config_dir / "sibling-state.json"
    sibling.write_text("{}")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert not (config_dir / "env").exists(), "tracker-owned env should be removed"
    assert sibling.exists(), "unrelated shared state must not be wiped"


def test_tracker_uninstall_removes_its_own_services(tmp_path):
    """The component still fully reverses the units it installed."""
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    units = home / ".config/systemd/user"
    units.mkdir(parents=True)
    for unit in (
        "codex-agent-tracker-tmux.service",
        "agent-command-center-tmux.service",
        "acc-harness-refresh.service",
    ):
        (units / unit).write_text("[Unit]\n")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert list(units.iterdir()) == [], "both tmux units should be removed"


def test_tracker_uninstall_cleans_up_an_otherwise_empty_config_dir(tmp_path):
    """With nothing else left, the shared dir should not linger."""
    home = tmp_path
    (home / ".local/bin").mkdir(parents=True)
    (home / ".config/systemd/user").mkdir(parents=True)
    config_dir = home / ".config/codex-agent-tracker"
    config_dir.mkdir(parents=True)
    (config_dir / "env").write_text("export X=1\n")

    subprocess.run(
        ["bash", "-c", _TRACKER_UNINSTALL_PROBE, "probe", str(home), str(ROOT_DIR)],
        text=True, capture_output=True, check=True,
    )

    assert not config_dir.exists()


def test_prompt_postflight_retires_generic_before_selecting_independent_skills(tmp_path):
    """Check the postflight selection command with its source unavailable.

    Parameters: tmp_path - temporary home used to capture the selection command.
    Returns: None.
    """
    print(f"tmp_path={tmp_path!r}")
    import subprocess

    components = (ROOT_DIR / "installer/components.sh").read_text()
    function = _extract_bash_function(components, "acc_configure_programming_prompts")
    command = tmp_path / ".local/bin/acc"
    command.parent.mkdir(parents=True)
    command.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/calls"\n')
    command.chmod(0o755)
    script = f'''
set -euo pipefail
TARGET_HOME="{tmp_path}"
AGENT_COMMAND_CENTER_COMMAND=acc
PROGRAMMING_PROMPTS_DIR="{tmp_path}/absent-source"
export PYTHONPATH="{ROOT_DIR}/scripts"
unset ACC_PP_DEFAULT_SKILLS
msg() {{ :; }}
log() {{ :; }}
install_global_instruction_tool() {{ :; }}
run_as_target() {{ "$@"; }}
{function}
acc_configure_programming_prompts
'''
    subprocess.run(["bash", "-c", script], check=True, capture_output=True)
    assert (tmp_path / "calls").read_text().splitlines() == [
        "pp disable --skill general-programming-guidelines",
        "pp enable --both --skill v2:commits,v2:worktree,v2:workflow,v2:docs,"
        "v2:testing,v2:srp,v2:commenting,v2:logging,v2:debug",
        "pp rebuild",
    ]
    print(None)


def test_afk_indicator_installs_status_hotkey_launcher_and_slot(tmp_path):
    """Register the AFK status hotkey slot with the env-configured binding.

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
mkdir -p "$TARGET_HOME/stub-bin"
printf '%s\n' '#!/usr/bin/env bash' 'if [ "${1:-}" = "-c" ]; then exit 0; fi' 'exec /usr/bin/python3 "$@"' > "$TARGET_HOME/stub-bin/python3"
chmod +x "$TARGET_HOME/stub-bin/python3"
export PATH="$TARGET_HOME/stub-bin:$PATH"
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
acc_hotkey_register() { printf 'register|%s|%s|%s|%s\n' "$1" "$2" "$3" "$4" >> "$TARGET_HOME/hotkey-calls"; }
acc_hotkey_unregister() { printf 'unregister|%s\n' "$1" >> "$TARGET_HOME/hotkey-calls"; }
source "$SCRIPT_DIR/lib/afk_indicator.sh"
run_as_target() { local status=0; "$@" || status=$?; return "$status"; }
systemctl() { printf '%s\n' "$*" >> "$TARGET_HOME/service-calls"; return 0; }
reload_systemd_daemon() { :; }
enable_systemd_service() { :; }
msg() { printf 'msg: %s\n' "$*" >&2; }
note_sudo_required() { :; }
export ACC_AFK_STATUS_HOTKEY="<Super>b"
configure_afk_indicator
test -f "$TARGET_HOME/.local/bin/acc_afk_hotkey.py"
test -f "$TARGET_HOME/.local/bin/acc-afk-indicator"
cmp "$SCRIPT_DIR/scripts/afk_windows.py" "$TARGET_HOME/.local/bin/afk_windows.py"
cp "$TARGET_HOME/.local/bin/acc-afk-status" "$TARGET_HOME/launcher-copy"
uninstall_afk_indicator
test ! -e "$TARGET_HOME/.local/bin/afk_windows.py"
'''
    result = subprocess.run(
        ["bash", "-c", shell, "afk-hotkey", str(tmp_path), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    bin_dir = tmp_path / ".local" / "bin"
    launcher = (tmp_path / "launcher-copy").read_text(encoding="utf-8")
    assert "--show" in launcher and "afk-show.pid" in launcher
    # The launcher must pick a tkinter-capable interpreter, not rely on the
    # shebang (system python3 often lacks python3-tk).
    assert "import tkinter" in launcher and '"$afk_python"' in launcher and ".venv/bin/python3" in launcher
    key_path = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/acc-afk-status/"
    calls = (tmp_path / "hotkey-calls").read_text(encoding="utf-8").splitlines()
    assert calls == [
        f"register|{key_path}|ACC AFK Status|<Super>b|/bin/bash {bin_dir}/acc-afk-status",
        f"unregister|{key_path}",
    ], calls
    settings = json.loads((tmp_path / ".local/state/codex-agent-tracker/settings.json").read_text(encoding="utf-8"))
    assert settings["afk_status_hotkey"] == "<Super>b"
    assert not (bin_dir / "acc-afk-status").exists()
    print(None)


def test_afk_indicator_default_binding_scans_free_super_letter(tmp_path):
    """Fall back to the scanned closest free <Super><letter> (d is reserved for hide-all-windows).

    Parameters: tmp_path - isolated target home.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
mkdir -p "$TARGET_HOME/stub-bin" "$TARGET_HOME/fake-bin"
printf '%s\n' '#!/usr/bin/env bash' 'if [ "${1:-}" = "-c" ]; then exit 0; fi' 'exec /usr/bin/python3 "$@"' > "$TARGET_HOME/stub-bin/python3"
chmod +x "$TARGET_HOME/stub-bin/python3"
# gsettings stub: the same plain <Super><letter> set as the live system, so d is free.
cat > "$TARGET_HOME/fake-bin/gsettings" <<'STUB'
#!/usr/bin/env bash
if [ "$1" = "list-recursively" ]; then
  for L in a c e l m n o p q r s v w x z; do printf "k ['<Super>%s']\n" "$L"; done
  exit 0
fi
printf "@as []\n"
STUB
chmod +x "$TARGET_HOME/fake-bin/gsettings"
export PATH="$TARGET_HOME/stub-bin:$TARGET_HOME/fake-bin:$PATH"
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
acc_hotkey_register() { printf 'register|%s|%s|%s|%s\n' "$1" "$2" "$3" "$4" >> "$TARGET_HOME/hotkey-calls"; }
source "$SCRIPT_DIR/lib/afk_indicator.sh"
run_as_target() { local status=0; "$@" || status=$?; return "$status"; }
systemctl() { return 0; }
reload_systemd_daemon() { :; }
enable_systemd_service() { :; }
msg() { :; }
note_sudo_required() { :; }
unset ACC_AFK_STATUS_HOTKEY
configure_afk_indicator
'''
    result = subprocess.run(
        ["bash", "-c", shell, "afk-default", str(tmp_path), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = (tmp_path / "hotkey-calls").read_text(encoding="utf-8").splitlines()
    assert len(calls) == 1 and calls[0].split("|")[3] == "<Super>f", calls
    settings = json.loads((tmp_path / ".local/state/codex-agent-tracker/settings.json").read_text(encoding="utf-8"))
    assert settings["afk_status_hotkey"] == "<Super>f"
    print(None)


def test_afk_status_launcher_runs_show_with_tkinter_capable_python(tmp_path):
    """Run the generated AFK launcher with either Python candidate providing Tk.

    Parameters: tmp_path - isolated home and tracker state.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True)
    (home / "projects" / "fake" / ".venv" / "bin").mkdir(parents=True)
    venv_py = home / "projects" / "fake" / ".venv" / "bin" / "python3"
    shell = r'''
set -euo pipefail
TARGET_HOME="$1"
TARGET_USER=test-user
SCRIPT_DIR="$2"
source "$SCRIPT_DIR/lib/acc_hotkeys.sh"
acc_hotkey_register() { :; }
acc_hotkey_unregister() { :; }
source "$SCRIPT_DIR/lib/afk_indicator.sh"
run_as_target() { local status=0; "$@" || status=$?; return "$status"; }
systemctl() { return 0; }
reload_systemd_daemon() { :; }
enable_systemd_service() { :; }
msg() { :; }
note_sudo_required() { :; }
id() { if [ "$1" = "-u" ]; then printf '1000\n'; else command id "$@"; fi; }
unset ACC_AFK_STATUS_HOTKEY
configure_afk_indicator
'''
    venv_bin = str(Path(sys.executable).parent)
    result = subprocess.run(
        ["bash", "-c", shell, "afk-launcher", str(home), str(ROOT_DIR)],
        capture_output=True, text=True, check=False,
        env={**os.environ, "PATH": venv_bin + ":/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    launcher = home / ".local" / "bin" / "acc-afk-status"
    assert launcher.is_file()
    indicator = home / ".local" / "bin" / "acc-afk-indicator"
    indicator.write_text(
        'import sys\nfrom pathlib import Path\n'
        'with (Path.home() / "record").open("a") as log:\n'
        '    print("SHOW", *sys.argv[1:], file=log)\n',
        encoding="utf-8",
    )
    preferred = indicator.with_name("python3")
    for candidate, label in ((preferred, "preferred"), (venv_py, "fallback")):
        candidate.write_text(
            "#!/usr/bin/env bash\n"
            f'if [ "${{1:-}}" = "-c" ]; then [ "$ACC_TEST_TK" = {label} ]; exit $?; fi\n'
            f'printf "PYTHON {label}\\n" >> "$HOME/record"\n'
            'exec "$ACC_TEST_PYTHON" "$@"\n',
            encoding="utf-8",
        )
        candidate.chmod(0o755)

    record = home / "record"
    for expected in ("preferred", "fallback"):
        record.unlink(missing_ok=True)
        run = subprocess.run(
            ["/bin/bash", str(launcher)], timeout=5, capture_output=True, text=True,
            env={"HOME": str(home), "PATH": os.defpath, "ACC_TEST_TK": expected,
                 "ACC_TEST_PYTHON": sys.executable},
        )
        assert run.returncode == 0, (expected, run.stderr)
        assert record.read_text(encoding="utf-8").splitlines() == [f"PYTHON {expected}", "SHOW --show"]
    print(None)


def test_antigravity_module_precedes_dispatcher_publication(tmp_path):
    """Keep ACC importable at the instant a reinstall publishes the tracker.

    Parameters: tmp_path - isolated installation directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    framework = _sibling_checkout("linux_installation_scripts_functions", "component_loader.sh")
    assert framework is not None
    installer = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    tracker_lib = (ROOT_DIR / "lib/codex_agent_tracker.sh").read_text()
    script = f"""
set -euo pipefail
TARGET_HOME={str(tmp_path)!r}
SCRIPT_DIR={str(ROOT_DIR)!r}
CODEX_AGENT_TRACKER_COMMAND=codex-agent-tracker
ISC_COMPONENT_LIB_DIR={str(framework)!r}
PROGRAMMING_PROMPTS_DIR="$TARGET_HOME/unused-prompts"
# Omit the independent token installer. Parameters: none. Returns: zero.
install_codex_token_counter_dependency() {{ printf 'parameters=none\\n0\\n'; }}
# Import the image module as soon as the tracker is published.
# Parameters: command and its arguments. Returns: command or import status.
run_as_target() {{
    printf 'parameters=%s\\n' "$*" >&2
    local status=0
    "$@" || status=$?
    if [[ "$status" == 0 && "$1" == mv && "${{!#}}" == */codex-agent-tracker ]]; then
        local bin_dir="$TARGET_HOME/.local/bin"
        PYTHONPATH="$bin_dir" python3 -c 'from antigravity_images import run_with_initial_images' || status=$?
    fi
    printf '%s\\n' "$status" >&2
    return "$status"
}}
{_extract_bash_function(tracker_lib, "install_acc_entrypoint")}
{_extract_bash_function(installer, "preinstall_agent_command_center_runtime")}
preinstall_agent_command_center_runtime
"""
    result = subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True,
        env={"HOME": str(tmp_path), "PATH": os.defpath},
    )
    assert result.returncode == 0, result.stderr
    module = tmp_path / ".local/bin/antigravity_images.py"
    assert module.read_bytes() == (ROOT_DIR / "scripts/antigravity_images.py").read_bytes()
    print(None)


def test_tracker_upgrades_token_only_collector(tmp_path):
    """Upgrade a token-only executable once and reuse the shared commit reader.
    Parameters: tmp_path - isolated installation and checkout.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    source = (ROOT_DIR / "scripts/install_standalone.sh").read_text()
    script = source[source.index("acc_install_owner_path() {"):source.index("\nCODEX_CLAUDE_SETUP_DIR=")]
    script += source[source.index("# Reuse the installed Codex collector"):source.index("# Refresh installed tracker runtime")]
    script += "\ninstall_codex_token_counter_dependency\n"
    target = tmp_path / ".local/bin/linux_codex_token_counter.py"
    target.parent.mkdir(parents=True)
    target.write_text("#!/usr/bin/env python3\n")
    target.chmod(0o755)
    owner = tmp_path / "owner"
    owner.mkdir()
    (owner / "install.sh").write_text(
        'test "$*" = "--select token_counter" || exit 2\n'
        'echo installed >> "$HOME/calls"\n'
        'cp "$SOURCE" "$HOME/.local/bin/linux_codex_token_counter.py"\n'
    )
    import linux_codex_token_counter as collector
    env = dict(os.environ, HOME=str(tmp_path), TARGET_HOME=str(tmp_path), SCRIPT_DIR=str(ROOT_DIR),
               CODEX_TOKEN_COUNTER_DIR=str(owner), SOURCE=collector.__file__)
    for _ in range(2):
        subprocess.run(["bash", "-ec", script], env=env, check=True)
        assert target.read_bytes() == Path(collector.__file__).read_bytes()
        assert (tmp_path / "calls").read_text() == "installed\n"
    print(None)
