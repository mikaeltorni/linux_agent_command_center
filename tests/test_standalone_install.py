#!/usr/bin/env python3
"""Tests for standalone Agent Command Center installation assets.

Components:
  - test_configure_installs_programming_prompt_module(): Verifies installer
    library copies the explicit prompt lifecycle helper next to the tracker.
  - test_standalone_installer_sources_shared_library(): Verifies standalone
    setup reuses the shared configuration helper instead of duplicating logic.

Usage:
  python3 tests/test_standalone_install.py

This module is a thin facade: the checks were split into sibling modules
tests/test_standalone_install_common.py (shared helpers/fixtures/constants) and
tests/test_standalone_install_<area>.py (components, deps_order, refresh, privileges, services, uninstall, afk_hotkey).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

__test__ = False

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
from test_standalone_install_components import (
    test_configure_installs_programming_prompt_module,
    test_configure_installs_claude_auth_token_helper,
    test_tracker_env_file_writes_are_chmod_600,
    test_configure_installs_tracker_project_context_module,
    test_prompt_history_reader_is_copied_by_both_install_paths,
    test_configure_installs_acc_project_environment_helper,
    test_configure_installs_workspace_monitor_runtime_dependencies,
    test_configure_installs_tracker_phrase_automation_module,
    test_configure_installs_agent_note_tags_module,
    test_configure_no_longer_installs_summarizer_modules,
    test_tracker_installs_all_project_local_python_imports,
    test_configure_links_standalone_kitty_title_repository,
    test_configure_does_not_install_agents_merge_automation,
    test_configure_does_not_install_bundled_skills,
    test_workflow_overlay_reader_is_installed_with_the_outline_helper,
    test_all_isolated_harnesses_leave_prompt_lifecycle_to_acc_pp,
    test_agent_sessions_is_default_on_component,
    test_kitty_titles_is_selectable_default_on_component,
    test_tts_announcements_is_an_optional_acc_component,
    test_shared_installer_generates_tracker_backed_helpers,
    test_standalone_installer_registers_git_identity_component,
    test_pxpipe_proxy_is_optional_tweaks_component_with_package_detection,
    test_pxpipe_runtime_is_installed_and_enabled_for_manual_package_activation,
)
from test_standalone_install_deps_order import (
    test_window_focus_renderer_is_a_linked_install_dependency,
    test_installer_sources_repo_paths_before_launcher_libraries,
    test_launcher_libraries_share_the_repo_paths_resolver,
    test_standalone_installer_sources_shared_library,
    test_standalone_framework_uses_packaged_support,
    test_standalone_installer_sources_lmstudio_defaults,
    test_agent_installers_are_owned_by_standalone_repository,
    test_standalone_installer_defines_qwen_codex_helper_deps,
    test_qwen_component_refreshes_tracking_without_runtime_provisioning,
)
from test_standalone_install_refresh import (
    test_standalone_installer_refreshes_tracker_before_delegated_setup,
    test_standalone_installer_rebuilds_installed_generated_tracker_runtime,
    test_standalone_installer_refreshes_installed_provider_wrappers,
    test_wrapper_refresh_rebuilds_present_launchers_without_resurrecting_removed_ones,
    test_generated_tracker_refresh_uses_real_install_markers,
    test_programming_prompts_are_not_installed_during_standalone_preflight,
    test_installer_postflight_configures_baseline_programming_skills,
    test_installer_baseline_includes_evaluation_verified_skills,
    test_acc_preflight_does_not_refresh_programming_prompt_files,
    test_qwen_refresh_does_not_reinstall_programming_skill,
    test_acc_does_not_install_programming_prompt_skills,
    test_standalone_installer_delegates_lmstudio_serving,
    test_codex_wrappers_export_tracker_run_id_for_notify_hooks,
    test_generated_wrappers_do_not_start_test_tts_overlay,
    test_standalone_tts_announcements_installer_is_opt_in,
    test_claude_loader_removes_retired_notify_hook,
    test_standalone_installer_retires_numbered_wrappers,
    test_shared_installer_delegates_kitty_remote_control,
    test_prompt_postflight_retires_generic_before_selecting_independent_skills,
    test_antigravity_module_precedes_dispatcher_publication,
    test_tracker_upgrades_token_only_collector,
)
from test_standalone_install_privileges import (
    test_acc_owns_interactive_repeatable_coding_model_configuration,
    test_linked_installers_delegate_non_interactively,
    test_sudo_user_based_delegations_inherit_privilege,
    test_lmstudio_log_runner_resolves_bin_dir_from_owner,
)
from test_standalone_install_services import (
    test_command_center_service_keeps_tmux_session_alive,
    test_command_center_runner_reloads_monitor_after_restart,
    test_harness_refresh_is_ordered_before_the_monitor_on_boot,
    test_login_refresh_skips_native_provider_builds,
    test_installer_refreshes_only_existing_afk_indicators,
    test_graphify_component_keeps_claude_and_removes_codex_registration,
)
from test_standalone_install_uninstall import (
    test_dispatcher_is_installed_for_every_selection,
    test_workstation_owner_installs_gtk_and_uses_system_python,
    test_wrapper_dispatcher_dependency_is_not_component_gated,
    test_setup_dependency_installs_even_with_no_components_selected,
    test_setup_dependency_installs_before_components,
    test_manifest_uses_the_core_hook_not_the_preflight,
    test_tracker_uninstall_keeps_the_core_tracker_binary,
    test_tracker_uninstall_preserves_unrelated_shared_config,
    test_tracker_uninstall_removes_its_own_services,
    test_tracker_uninstall_cleans_up_an_otherwise_empty_config_dir,
)
from test_standalone_install_afk_hotkey import (
    test_afk_indicator_installs_status_hotkey_launcher_and_slot,
    test_afk_indicator_default_binding_scans_free_super_letter,
    test_afk_status_launcher_runs_show_with_tkinter_capable_python,
)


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
