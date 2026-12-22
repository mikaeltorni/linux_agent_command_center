#!/usr/bin/env python3
"""Tests for Agent Command Center tracker runtime helpers.

Components:
  - load_tracker_module(): Imports the executable tracker script as a module.
  - test_agent_metadata_env_uses_codex_agent_display(): Verifies command labels.

These tests exercise pure helper behavior only; they do not launch agents or
touch the user's installed tracker state.

This module is a thin facade: the checks were split into sibling modules
tests/test_agent_tracker_runtime_common.py (shared helpers/fixtures/constants) and
tests/test_agent_tracker_runtime_<area>.py (finish_speech, runtime_sources, oauth, launch_env, hooks_events, titles, queue, parsers, resume_pickers, models, tts_cmds, feature_key, session_watch).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import argparse
import importlib.util
import io
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace
import pytest
from contextlib import redirect_stdout, contextmanager
from datetime import datetime
from importlib.machinery import SourceFileLoader
from pathlib import Path
import tracker_project_context
import tracker_sessions

__test__ = False

from test_agent_tracker_runtime_common import (
    ROOT,
    TRACKER_PATH,
    _TtyStdin,
    _capture_agent_tts,
    _patch_qr_direct_launch,
    _silent_args,
    _write_lmstudio_selection,
    load_tracker_module,
)
from test_agent_tracker_runtime_finish_speech import (
    test_async_speech_uses_agent_terminal_context_not_monitor,
    test_prompt_start_speech_carries_tracked_agent_pid,
    test_finish_speech_carries_tracked_agent_pid,
    test_tracker_finish_does_not_announce_on_wrapper_exit,
    test_tracker_finish_ignores_stored_completion_message_without_hook,
    test_end_hook_can_announce_after_wrapper_exit,
    test_expired_retired_turn_cannot_announce,
    test_announce_finish_once_reuses_stored_feature_label,
    test_announce_finish_once_explicit_message_wins_over_stored_label,
    test_feature_labels_are_isolated_by_session_in_the_same_project,
    test_summarized_completion_uses_its_session_label_after_concurrent_prompt,
    test_finish_tts_reuses_session_title_after_legacy_cache_ttl,
    test_keyed_finish_never_summarizes_a_later_prompt_when_title_is_missing,
)
from test_agent_tracker_runtime_runtime_sources import (
    test_tracker_discovers_fork_binary_processes,
    test_loaded_runtime_sources_are_limited_to_the_dispatcher_directory,
    test_runtime_source_guard_waits_for_a_stable_installed_generation,
    test_runtime_change_reexec_preserves_monitor_command,
)
from test_agent_tracker_runtime_oauth import (
    test_claude_oauth_token_loader_reads_only_a_private_file,
    test_claude_oauth_token_loader_rejects_insecure_file,
    test_claude_oauth_token_loader_prefers_explicit_environment,
    test_claude_oauth_token_is_loaded_at_the_child_launch_boundary,
)
from test_agent_tracker_runtime_launch_env import (
    test_agent_metadata_env_uses_codex_agent_display,
    test_claude_metadata_uses_pxpipe_when_package_is_detected,
    test_claude_and_codex_alias_families_route_to_their_backends,
    test_claude_launch_falls_back_directly_when_pxpipe_cannot_start,
    test_voice_label_uses_short_runtime_names,
    test_non_codex_launches_are_tracker_managed,
    test_launch_agent_attaches_completion_message_to_runtime_env,
    test_launch_agent_passes_project_metadata_for_qa_and_ca,
    test_launch_agent_places_reasoning_override_before_resume,
    test_launch_agent_filters_global_programming_skills_when_ca_is_disabled,
    test_codex_launch_filter_keeps_installer_owned_skills,
    test_launch_agent_preserves_prompt_with_native_skill_delivery,
    test_launch_agent_no_skills_preserves_vanilla_prompt_and_skill_config,
    test_no_skills_flag_is_available_across_harness_commands,
    test_no_skills_keeps_default_goal_unless_no_goal_is_requested,
    test_launch_agent_keeps_clean_prompt_for_focused_copy,
    test_codex_style_resumes_pin_default_project,
    test_grok_interactive_launch_uses_positional_prompt,
    test_claude_launch_uses_native_effort_and_resume_flags,
    test_claude_metadata_env_enables_demo_privacy_mode,
)
from test_agent_tracker_runtime_hooks_events import (
    test_codex_session_complete_waits_for_end_hook,
    test_turn_complete_accepts_codex_agent_run_token,
    test_turn_complete_ignores_hook_before_prompt_start,
    test_session_start_after_codex_hook_preserves_first_start,
    test_session_events_keep_their_bound_agent_when_cwds_match,
    test_rate_limit_stops_only_the_blocked_codex_account,
    test_turn_complete_announces_every_prompt_of_a_session,
    test_turn_complete_ignores_stale_turn_id,
    test_turn_start_rearms_claude_finish_announcements,
    test_codex_session_events_supply_start_speech_when_hook_is_absent,
)
from test_agent_tracker_runtime_titles import (
    test_terminal_prompt_title_compacts_and_truncates_tty_output,
    test_terminal_prompt_title_skips_non_tty,
    test_terminal_prompt_title_locks_kitty_window,
    test_terminal_prompt_title_falls_back_when_kitty_rpc_times_out,
    test_prompt_title_with_git_context_includes_project_and_commit,
    test_session_attach_passes_restored_title_to_terminal_setter,
    test_raw_cli_session_attach_spawns_branded_window_and_closes_source,
    test_new_terminal_restore_routes_to_workspace_monitor,
    test_terminal_prompt_title_targets_kitty_without_tty,
    test_terminal_prompt_title_writes_captured_terminal_device,
    test_codex_followup_user_message_updates_captured_kitty_title,
    test_launch_sets_terminal_title_from_deferred_summary,
    test_codex_title_override_uses_trailing_multiword_title_without_summarizing,
    test_empty_trailing_title_override_keeps_summary_generation,
    test_resume_prompt_keeps_trailing_title_like_tokens,
    test_summarized_prompt_title_falls_back_when_kitty_absent,
    test_summarized_prompt_title_reuses_stored_session_label,
    test_summarized_prompt_title_stores_label_on_first_prompt,
)
from test_agent_tracker_runtime_queue import (
    test_queue_commands_log_state_transitions,
    test_mark_running_queue_done_logs_orphan_transition,
    test_followup_chain_allows_qwen_interrupt_without_queue_id,
    test_finished_queue_id_does_not_clear_followup_chain,
    test_queued_qwen_turn_preserves_selector_model_env,
    test_queued_qwen_resume_pins_default_project,
)
from test_agent_tracker_runtime_parsers import (
    test_ca_passes_reasoning_separately_from_prompt,
    test_qa_goal_preserves_goal_prefix_for_local_activation,
    test_qa_literal_goal_prompt_is_preserved,
    test_ca_parser_accepts_gpt6_max_and_ultra_effort,
    test_reasoning_effort_accepts_spelled_out_aliases_for_all_launchers,
    test_opencode_variants_accept_spelled_out_aliases,
    test_tracker_parser_accepts_goal_and_supergoal_shortcuts,
    test_copy_prompt_parser_reuses_goal_controls,
    test_copy_prompt_without_arguments_reads_interactive_stdin,
    test_copy_prompt_copies_final_prompt_and_notifies,
    test_copy_prompt_reports_missing_clipboard_backend,
    test_goal_default_on_prefixes_without_flag,
    test_antigravity_launches_default_to_goal,
    test_antigravity_goal_never_double_prefixed_and_bare_stays_empty,
    test_no_goal_flag_suppresses_default,
    test_goal_default_off_requires_explicit_flag,
    test_goal_and_no_goal_are_mutually_exclusive,
    test_commit_mode_ignores_goal_default,
    test_prefix_goal_does_not_double_prefix,
    test_goal_default_setting_round_trips,
    test_commit_alias_parser_accepts_flags,
    test_commit_aliases_apply_workflow_and_project_titles,
    test_prompt_from_args_allow_empty_does_not_read_stdin,
    test_bare_commit_alias_runs_commit_skill_without_prompt,
    test_ca_goal_supergoal_prefixes_and_researches,
    test_ca_supergoal_also_uses_goal_prefix,
    test_sg_search_prints_supergoal_results,
    test_duckduckgo_supergoal_parser_unescapes_html,
)
from test_agent_tracker_runtime_resume_pickers import (
    test_qr_without_prompt_launches_cwd_resume_picker,
    test_qra_without_prompt_launches_resume_all_picker,
    test_qr_prompt_direct_launch_marks_followup_chain,
    test_qr_direct_launch_preserves_prompt_with_native_skill_delivery,
    test_qr_without_prompt_queues_cwd_picker_when_slot_busy,
    test_all_repos_resume_commands_dispatch_and_default,
    test_codex_resume_all_appends_all_flag,
    test_clr_repo_menu_resumes_selected_session,
    test_clra_execs_native_cline_history,
    test_ccra_cross_project_picker_resumes_in_session_dir,
)
from test_agent_tracker_runtime_models import (
    test_default_model_for_kind_uses_pinned_codex_and_runtime_configs,
    test_claude_model_env_survives_tracked_launch_boundary,
    test_default_model_for_kind_reads_openrouter_and_nvidia_env,
    test_agent_metadata_env_keeps_dotted_model_version,
    test_persisted_lmstudio_model_resolves_profile_id_to_model_key,
    test_persisted_lmstudio_model_missing_state_returns_empty,
)
from test_agent_tracker_runtime_tts_cmds import (
    test_cmd_voice_delegates_to_agent_tts,
    test_cmd_announce_delegates_to_agent_tts,
    test_start_registration_is_silent_until_prompt_hook,
    test_clarify_parser_accepts_question_from_notify_hook,
    test_cmd_clarify_delegates_to_agent_tts,
    test_cmd_announce_refired_finish_dedups_without_resummarizing,
    test_cmd_announce_distinct_claude_tasks_inside_dedup_window_both_speak,
    test_cmd_announce_degrades_without_engine,
    test_cmd_silent_delegates_to_agent_tts,
    test_cmd_speed_delegates_to_agent_tts,
    test_cmd_volume_delegates_to_agent_tts,
    test_announce_recently_spoken_suppresses_refired_hook,
    test_announce_recently_spoken_disabled_with_zero_window,
    test_warning_for_status_only_for_billing_failures,
    test_warning_voice_default_and_override,
    test_codex_voice_default_is_unused_energetic_female,
    test_tts_delegation_pronounces_numeric_dots,
)
from test_agent_tracker_runtime_feature_key import (
    test_launch_feature_key_is_process_stable_and_never_inherited,
    test_agent_metadata_env_exports_the_launch_feature_key,
    test_agent_metadata_env_persists_phrase_automation_session_link,
    test_cmd_start_records_the_feature_key_from_the_launch_environment,
    test_finish_announcement_uses_its_own_session_label_not_a_later_launch,
    test_finish_with_a_feature_key_never_reads_the_project_wide_label,
)
from test_agent_tracker_runtime_session_watch import (
    test_monitor_runs_inside_independent_status_publisher,
    test_status_registry_reads_do_not_lock_or_rewrite_saved_sessions,
    test_session_roots_include_registered_codex_accounts,
    test_watch_recovers_exact_account_turn_without_replaying_history,
    test_stale_session_end_cannot_complete_a_newer_turn,
    test_reopened_historical_unfinished_turn_does_not_restart_timer,
    test_foreign_account_rollout_cannot_end_another_project_turn,
    test_registered_task_starts_before_delayed_turn_context,
    test_startup_waits_for_exact_registry_identity_then_recovers,
)
