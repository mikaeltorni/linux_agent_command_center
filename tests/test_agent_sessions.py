#!/usr/bin/env python3
"""Tests for agent tmux session registry, launch wrap, and session list.

This module is a thin facade: the checks were split into sibling modules
tests/test_agent_sessions_common.py (shared helpers/fixtures/constants) and
tests/test_agent_sessions_<area>.py (transfer_batch, prompt_history, config_flags, registry, wrap_launch, raw_launch, browse_menu, installer, restore, titles, spawn_terminal, create_wrap, runtime_ids, close_source, placement, history_defaults, focused_title, startup_restore).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import argparse
import importlib.util
import json
import os
import pty
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from importlib.machinery import SourceFileLoader
from pathlib import Path
from uuid import UUID
import pytest
import tracker_sessions
from acc_workspace_placement import ProjectPlacement

__test__ = False

from test_agent_sessions_common import (
    ROOT,
    SCRATCH,
    TRACKER_PATH,
    _Stderr,
    _TerminalProcess,
    _raw_launch_outcome,
    _stub_inplace_placement,
    _stub_spawn_placement,
    load_tracker_module,
)
from test_agent_sessions_transfer_batch import (
    test_stopped_codex_batch_sources_use_published_phase_and_pinned_secondary_account,
    test_stopped_codex_batch_uses_existing_transfer_command_without_closing_picker,
    test_stopped_codex_batch_reports_missing_receiver,
    test_stopped_codex_batch_refuses_usage_limited_destination,
    test_destination_limit_probe_checks_only_selected_live_codex_account,
    test_failed_transfer_restores_source_note_and_eligibility,
    test_transfer_receiver_health_rejects_usage_limit,
    test_transfer_does_not_retarget_note_when_receiver_is_usage_limited,
    test_batch_transfer_focuses_receiving_tmux_client_window,
    test_stopped_codex_batch_does_not_open_menu_when_no_sources,
    test_stopped_codex_batch_destination_picker_uses_arrow_and_enter,
    test_stopped_batch_and_individual_transfer_share_account_list_layout,
    test_transfer_picker_consumes_complete_mouse_report_before_escape,
    test_transfer_picker_exits_when_tty_input_closes,
    test_batch_picker_ignores_mouse_report_then_esc_cancels,
    test_stopped_codex_batch_rejects_stale_status,
)
from test_agent_sessions_prompt_history import (
    test_prompt_history_title_selects_only_matching_registered_session,
    test_prompt_history_without_flags_uses_callers_tmux_session,
    test_prompt_history_json_emits_exact_title_scoped_prompts,
)
from test_agent_sessions_config_flags import (
    test_sessions_enabled_respects_env,
    test_restore_on_boot_disabled_by_default,
    test_restore_on_boot_honors_explicit_enable,
)
from test_agent_sessions_registry import (
    test_record_list_and_touch_round_trip,
    test_record_session_persists_original_prompt_for_focused_copy,
    test_resolve_summary_label_uses_feature_cache,
    test_session_summary_label_does_not_expire_with_project_cache,
    test_resolve_summary_label_strips_goal_prefix_and_never_uses_raw_marker,
    test_format_plain_row_contains_required_fields,
    test_transfer_receiver_gets_reserved_session_tag_and_browser_badge,
    test_mark_transfer_source_session_adds_reserved_tag_idempotently,
    test_normal_session_has_no_transfer_session_tag,
    test_resolve_transfer_session_accepts_registry_id_and_tmux_name,
    test_resolve_transfer_session_by_window_title_uses_published_title,
    test_resolve_transfer_session_by_window_title_accepts_published_truncation,
    test_record_session_stores_launch_metadata,
    test_record_session_reassigns_phrase_automation_note_link,
)
from test_agent_sessions_wrap_launch import (
    test_raw_cli_uses_new_terminal_but_notes_attach_in_place,
    test_transfer_receiver_uses_new_terminal_even_when_linked_to_notes,
    test_wrap_launch_in_tmux_creates_session_and_attaches,
    test_transfer_wrap_registers_receiver_and_replaces_temporary_menu_window,
    test_concurrent_claude_wraps_claim_distinct_runtime_ids_before_launch,
    test_claude_restore_drops_creation_session_id_before_resume,
    test_restore_keeps_assigned_claude_id_when_transcript_probe_lags,
    test_exec_agent_command_wraps_covered_kinds,
    test_exec_agent_command_wraps_grok_in_tmux_with_worktree,
    test_exec_agent_command_skips_wrap_when_session_run_active,
    test_transfer_receiver_wraps_when_source_session_marker_is_inherited,
    test_normal_launch_still_skips_wrap_when_sessions_are_disabled,
)
from test_agent_sessions_raw_launch import (
    test_raw_launch_routes_a_native_wrapper_through_tmux,
    test_raw_codex_default_launch_uses_luna_for_selected_account,
    test_raw_codex_explicit_model_skips_rate_limit_fallback,
    test_raw_launch_executes_informational_probes_without_lifecycle,
    test_raw_launch_runs_noninteractive_codex_subcommands_directly,
    test_raw_launch_still_wraps_interactive_codex_sessions,
    test_raw_launch_subcommand_bypass_is_codex_family_only,
    test_informational_probe_detection_stops_at_literal_argument_separator,
    test_direct_provider_wrappers_delegate_to_raw_launch,
    test_generated_wrappers_honor_untracked_informational_reentry,
    test_codex_probe_inside_agent_reenters_dispatcher_without_tracking,
    test_raw_launch_rejects_an_empty_native_command,
)
from test_agent_sessions_browse_menu import (
    test_sessions_list_plain_cli,
    test_browse_uses_zenity_overlay_without_tty,
    test_terminal_browser_transfers_highlighted_session,
    test_transfer_agent_menu_types_prompt_and_uses_only_vertical_selection,
    test_transfer_agent_menu_selects_registered_codex_instance,
    test_transfer_agent_menu_selects_model_after_codex_instance,
    test_transfer_agent_menu_selects_reasoning_after_model,
    test_transfer_agent_menu_escape_cancels,
)
from test_agent_sessions_installer import (
    test_installer_registers_default_on_agent_sessions_component,
    test_installer_wires_super_s_hotkey,
)
from test_agent_sessions_restore import (
    test_build_restore_command_uses_resume_not_initial_prompt,
    test_build_restore_command_opencode_uses_session_id,
    test_should_accept_runtime_session_id_rejects_claimed_and_existing_ids,
    test_build_restore_command_codex_style_resume,
    test_record_observed_gpt6_repairs_codex_restore_command_without_model_flag,
    test_record_observed_codex_display_name_uses_model_id,
    test_restore_repairs_legacy_codex_display_name_without_registry_rewrite,
    test_record_observed_model_replaces_stale_claude_model_flag,
    test_record_observed_model_keeps_model_flag_for_opencode,
    test_launcher_managed_kinds_do_not_duplicate_model_on_restore,
    test_launcher_managed_kind_strips_pre_existing_model_flag,
    test_bare_codex_launch_does_not_corrupt_executable_position,
    test_build_restore_command_repairs_misplaced_executable,
    test_update_runtime_session_id_persists_to_registry,
    test_restore_session_recreates_missing_tmux,
    test_prune_sessions_aborts_when_no_keep_target,
    test_prune_sessions_keeps_current_tmux_session,
    test_attach_restores_gone_session_before_tmux_attach,
    test_attach_tmux_session_updates_outer_terminal_title,
    test_restore_all_sessions_only_restores_missing,
    test_cmd_sessions_prune_fails_when_no_current_session,
    test_cmd_sessions_restore_noop_when_boot_restore_disabled,
)
from test_agent_sessions_titles import (
    test_session_window_title_reuses_kitty_description_and_worktree,
    test_session_window_title_falls_back_to_launch_repo,
    test_session_window_title_resolves_grok_worktree,
    test_session_worktree_uses_transcript_when_live_pane_stays_at_main,
    test_session_worktree_prefers_live_linked_pane_over_transcript,
    test_rescan_live_session_titles_rewrites_bare_ai_only_summary,
    test_rescan_live_session_titles_updates_when_worktree_moves,
    test_rescan_default_write_path_is_apply_session_window_title,
    test_apply_session_window_title_updates_outer_kitty,
    test_attach_in_new_terminal_uses_summary_title,
    test_session_exec_strips_double_dash_before_agent_command,
    test_attach_new_terminal_schedules_title_reassert,
    test_reassert_session_title_applies_full_title,
)
from test_agent_sessions_spawn_terminal import (
    test_spawn_terminal_uses_provider_class_for_kitty,
    test_antigravity_launch_spawns_branded_kitty_like_codex,
    test_spawn_terminal_can_close_kitty_when_command_finishes,
    test_spawn_terminal_routes_project_monitor_after_kitty_maps,
    test_spawn_terminal_routes_workspace_without_a_monitor_row,
    test_spawn_terminal_keeps_project_workspace_when_the_view_is_unknown,
    test_spawn_terminal_skips_placement_for_untagged_project,
    test_transfer_source_workspace_reads_attached_x11_window,
    test_transfer_terminal_uses_source_workspace_when_project_is_untagged,
    test_close_launching_kitty_window_targets_only_source_pane,
    test_spawn_terminal_falls_back_when_kitty_exits,
    test_spawn_terminal_keeps_live_kitty,
    test_spawn_terminal_reports_failure_when_every_foreground_terminal_exits,
)
from test_agent_sessions_create_wrap import (
    test_browse_empty_sessions_shows_zenity_info,
    test_create_tmux_agent_session_chains_remain_on_exit,
    test_create_tmux_agent_session_quiet_suppresses_tmux_output,
    test_two_sequential_wraps_keep_first_session_live,
    test_notes_wrap_attaches_in_place_even_with_other_live_sessions,
    test_prune_greeting_harness_sessions_removes_matching_rows,
    test_wrap_spawn_new_terminal_when_inside_tmux,
    test_notes_wrap_attaches_in_place_for_first_session,
    test_notes_linked_plain_kitty_wrap_uses_branded_new_terminal,
)
from test_agent_sessions_runtime_ids import (
    test_restore_session_rejects_resolver_pre_launch_runtime_id,
    test_restore_session_rejects_stale_runtime_id_and_falls_back,
    test_codex_wrapper_start_does_not_persist_pre_launch_runtime_id,
    test_wrap_launch_spawns_detached_runtime_session_capture,
    test_cmd_capture_runtime_session_id_persists_new_upstream_id,
    test_codex_runtime_validation_rejects_other_parallel_launch,
    test_codex_runtime_validation_accepts_matching_image_launch,
    test_codex_runtime_lookup_matches_parallel_launch_prompts,
)
from test_agent_sessions_close_source import (
    test_close_transfer_source_kills_only_authorized_source,
    test_close_transfer_source_refuses_unmarked_or_self_source,
    test_close_transfer_source_cli_reports_success,
    test_transfer_source_close_does_not_announce_old_agent_finish,
)
from test_agent_sessions_placement import (
    test_inplace_attach_moves_the_launching_window_to_the_project,
    test_inplace_attach_places_a_workspace_only_project,
    test_inplace_attach_keeps_project_workspace_when_the_view_is_unknown,
    test_inplace_attach_leaves_an_untagged_project_alone,
    test_inplace_attach_without_a_project_path_places_nothing,
    test_inplace_attach_survives_a_placement_lookup_failure,
    test_rescan_places_newly_discovered_project,
)
from test_agent_sessions_history_defaults import (
    test_new_tmux_pane_has_maximum_history_before_output,
    test_native_launch_applies_history_defaults_without_changing_prompt,
    test_history_defaults_leave_information_probes_untouched,
    test_history_defaults_preserve_explicit_modes_and_headless_commands,
)
from test_agent_sessions_focused_title import (
    test_focused_title_lookup_reads_only_matching_summary_transcripts,
    test_focused_title_lookup_accepts_changed_count_but_checks_worktree,
)
from test_agent_sessions_startup_restore import (
    test_native_goal_launch_capture_matches_goal_event,
    test_restore_codex_model_display_labels,
    test_concurrent_startup_attaches_claim_inferred_conversations_once,
    test_cmd_sessions_restore_antigravity_exact_conversation,
    test_cmd_sessions_restore_selects_only_detached_panes,
    test_cmd_sessions_restore_ignores_saved_window_pins,
)
