"""Tests for isolated ChatGPT Codex account instances.

``acc ca instance create/list/remove`` provisions extra ``CODEX_HOME``
directories so multiple ChatGPT logins can run at once. ``ACC_CODEX_INSTANCE``
selects which home ``ca``/``cr``/``cac`` and bare ``codex`` use. Tests never
open a terminal: login spawn is injected.

This module is a thin facade: the checks were split into sibling modules
tests/test_codex_account_instances_common.py (shared helpers/fixtures/constants) and
tests/test_codex_account_instances_<area>.py (create_remove, login_console, dispatcher, env, shortcuts, retarget, launchers, move, state_agents, rate_limit).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import base64
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing, contextmanager
from importlib.machinery import SourceFileLoader
from pathlib import Path
import pytest
from codex_account_instances import INSTANCE_ENV, CodexInstanceError, configure_codex_priority, create_instance, format_instance_list, list_instances, move_instance, preferred_codex_instance, remove_instance, resolve_instance, resolve_selected_instance, run_instance_command, run_login_console, select_instance, selected_codex_home, selected_instance_id
from tracker_sessions import get_session, get_session_by_tmux_name, record_session

__test__ = False

from test_codex_account_instances_common import (
    ROOT,
    SCRIPTS,
    _ConsoleScript,
    _fake_jwt,
    _fake_spawn_recorder,
    _install_codex_account_launchers,
    _run_console_script,
    _seed_state_agents,
    isolated_home,
    load_tracker,
)
from test_codex_account_instances_create_remove import (
    test_list_seeds_primary_instance,
    test_create_provisions_isolated_home_without_copying_auth,
    test_create_preserves_existing_instance_skill,
    test_create_opens_login_console_instead_of_browser,
    test_create_reuses_lowest_unused_id,
    test_remove_deletes_extra_home_and_refuses_primary,
    test_remove_keep_home_leaves_directory,
    test_list_reports_login_from_auth_without_exposing_token,
    test_instance_remove_without_id_fails,
)
from test_codex_account_instances_login_console import (
    test_instance_login_opens_one_console_per_account,
    test_instance_login_rejects_bad_operands,
    test_instance_login_reports_terminal_failure,
    test_login_console_waits_for_enter_before_codex_login,
    test_login_console_closed_before_enter_never_logs_in,
    test_login_console_retries_after_failed_login,
    test_login_console_rejects_unknown_instance,
    test_second_login_console_for_same_account_exits,
    test_login_consoles_take_turns_on_the_localhost_callback,
    test_console_entrypoint_runs_codex_login_only_after_enter,
    test_console_entrypoint_rejects_bad_operands,
)
from test_codex_account_instances_dispatcher import (
    test_ca_instance_list_is_not_a_launch_prompt,
    test_ca_instance_create_and_remove_through_dispatcher,
    test_oa_instance_create_stays_a_prompt,
    test_ca_hello_still_launches,
)
from test_codex_account_instances_env import (
    test_resolve_selected_instance_uses_env,
    test_resolve_rejects_unknown_instance,
    test_launch_env_uses_selected_codex_home,
    test_launch_env_default_stays_primary,
    test_unknown_instance_env_fails_metadata,
    test_help_documents_instance_env_and_commands,
)
from test_codex_account_instances_shortcuts import (
    test_ca2_shortcut_selects_instance_two,
    test_ca1_shortcut_selects_primary,
    test_cx1_matches_ca1_with_model_and_effort_flags,
    test_cx2_persists_selection_and_bare_cx_reuses_it,
    test_no_flag_ca1_argv_pins_astra_medium,
    test_ca1_forwards_explicit_high_on_argv,
    test_codex_default_model_and_effort_allow_overrides,
    test_ca2_keeps_flags_and_multiword_prompt,
    test_cr2_and_cac2_rewrite_to_family_commands,
    test_unknown_ca9_fails_before_launch,
    test_wrapper_template_pins_instance_from_command_name,
    test_ca2_then_plain_ca_reuses_instance_two,
    test_ca1_reselects_primary_for_later_ca,
    test_list_marks_the_selected_instance,
    test_cat2_switches_the_login_without_launching,
    test_cat1_switches_back_to_the_primary_login,
    test_cat2_rejects_flags_and_prompts,
    test_unknown_cat9_does_not_change_the_selection,
)
from test_codex_account_instances_retarget import (
    test_retarget_rewrites_session_home_and_reloads,
    test_retarget_by_tmux_name_without_reload,
    test_retarget_without_session_rejects_global_selection,
    test_retarget_unknown_tmux_fails,
)
from test_codex_account_instances_launchers import (
    test_codex_account_launchers_are_installed_for_every_instance,
    test_codex2_pins_the_instance_for_one_raw_run,
    test_codexn_does_not_persist_the_selection,
    test_codex_account_launcher_reports_a_missing_wrapper,
    test_priority_command_and_cx_launch,
)
from test_codex_account_instances_move import (
    test_remove_selected_extra_falls_back_to_primary,
    test_remove_clears_session_bindings_and_login_files,
    test_remove_keep_home_still_clears_bindings,
    test_remove_clears_priority_of_removed_instance,
    test_move_renumbers_instance_everywhere,
    test_move_rejects_primary_unknown_occupied_and_existing_home,
    test_move_via_instance_command,
    test_instance_move_keeps_native_rollouts_resumable,
    test_instance_move_preserves_account_on_native_index_error,
)
from test_codex_account_instances_state_agents import (
    test_remove_clears_state_agent_bindings,
    test_move_rewrites_state_agent_bindings,
)
from test_codex_account_instances_rate_limit import (
    test_bare_codex_launch_defers_model_to_account_rate_limit,
)
