"""Tests for ACC-owned lifecycle status derivation and publication.

This module is a thin facade: the checks were split into sibling modules
tests/test_agent_status_publisher_common.py (shared helpers/fixtures/constants) and
tests/test_agent_status_publisher_<area>.py (rate_limit, outline, phase, snapshot, effort, scroll, draft, working, goal, accounts, worktree, install, timers, history, background, questions, review, antigravity).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
import pytest
import agent_status_publisher as publisher
from agent_phase_resolve import PHASE_ATTN, PHASE_DONE, PHASE_DRAFT, PHASE_INTERRUPTED, PHASE_RUNNING, PHASE_STOPPED, codex_footer_elapsed_seconds, live_text_box_draft_text, live_text_box_has_draft, live_text_box_present, pane_has_active_goal, pane_turn_completed, pane_turn_in_progress, resolve_lifecycle_decision, resolve_lifecycle_phase
from agent_activity_age import GOAL_TIMER_RGB, RUN_TIMER_RGB, activity_ages_for_entries
from agent_work_history import WORK_HISTORY_FILENAME, WorkHistory
from agent_status_publisher import AgentStatusEntry, apply_outlines_from_entries, activity_content_lines, build_agent_status_entries, build_status_snapshot, is_agent_write_change, log_phase_transitions, pane_write_fingerprint, publish_agent_status_tick, publisher_runtime_metadata, read_status_snapshot, snapshot_path, update_pane_activity, write_status_snapshot
from stale_pane_monitor import INTERRUPTED_RUN_PHASE, STOPPED_RUN_PHASE

__test__ = False

from test_agent_status_publisher_common import (
    ANTIGRAVITY_PICKER,
    VIBE_PICKER,
    _antigravity_pools_quota,
    _claude_pane,
    _claude_working_pane,
    _codex_registry_row,
    _codex_working_pane,
    _grok_pane,
    _grok_working_pane,
    _isolate_rate_limit_poller,
    _now,
    _realistic_sticky_prompt_scroll_pair,
    _restore_history,
    assert_question_speech,
)
from test_agent_status_publisher_rate_limit import (
    test_codex_auto_continue_publishes_reset_countdown_without_note,
    test_queued_reset_requires_visible_auto_continue,
    test_codex_rate_limit_headsup_advances_terminal_activity_age,
    test_rate_limit_stops_the_timer_before_the_hook_finalizes,
    test_rate_limit_poller_preserves_a_typed_console_draft,
    test_rate_limited_draft_starts_after_one_nonspace_character,
    test_provider_retry_pauses_runtime_accumulation_and_preserves_quota_countdown,
)
from test_agent_status_publisher_outline import (
    test_outline_publisher_sends_terminal_banners_to_the_shared_frame_host,
    test_outline_publisher_sends_note_tags_to_the_shared_frame_host,
    test_outline_publisher_sends_activity_ages_to_the_top_right_label,
    test_outline_publisher_survives_an_activity_age_failure,
    test_outline_age_label_uses_the_worktree_change_time,
    test_outline_publisher_routes_each_project_workflow_to_its_terminal,
    test_outline_publisher_prefers_the_sessions_own_workflow_file,
    test_outline_publisher_sends_completion_identity_only_for_done,
)
from test_agent_status_publisher_phase import (
    test_resolve_lifecycle_phase_running_done_stopped_draft_attn,
    test_in_flight_footer_beats_a_project_wide_attention_pulse,
    test_typed_draft_beats_a_project_wide_attention_pulse,
    test_attention_pulse_still_wins_on_a_quiet_terminal,
    test_completed_turn_clears_an_older_attention_pulse,
    test_finished_footer_supersedes_a_stale_spinner_and_active_hook,
    test_current_codex_worked_for_footer_settles_a_missed_stop_hook,
    test_a_new_turn_is_not_hidden_by_the_previous_completed_footer,
    test_codex_warning_footer_keeps_the_empty_composer_detectable,
    test_publisher_respects_completed_footer_when_stop_hook_was_missed,
    test_finished_session_stays_done_while_the_account_is_rate_limited,
    test_lifecycle_decision_records_the_winning_running_evidence,
    test_quiet_sample_between_ticks_does_not_end_a_running_run,
    test_sustained_quiet_still_settles_to_done,
    test_typing_a_draft_does_not_count_as_agent_pane_activity,
    test_real_agent_output_still_changes_the_fingerprint,
    test_draft_typing_reports_draft_not_running,
    test_prose_mentioning_the_interrupt_key_is_not_in_progress,
    test_spinner_high_in_scrollback_is_not_in_progress,
    test_quiet_claude_spinner_pane_stays_running,
    test_working_codex_pane_with_placeholder_stays_running,
    test_finished_claude_pane_with_draft_still_reports_draft,
    test_native_codex_turn_keeps_status_and_clock_through_redraws,
    test_completion_survives_boot_before_terminal_is_reopened,
    test_vibe_completed_reply_does_not_create_an_answer_wait,
    test_vibe_composer_drafts_reach_console_status,
    test_vibe_native_spinner_keeps_quiet_turn_on_afk_display,
)
from test_agent_status_publisher_snapshot import (
    test_build_and_write_snapshot_publishes_phases_for_live_and_done,
    test_snapshot_note_index_keeps_live_run_when_dead_duplicate_follows,
    test_publish_tick_writes_snapshot_without_outlines,
    test_publish_tick_records_a_finished_instance_and_skips_a_running_one,
    test_phase_transition_tracking_is_stable_and_prunes_missing_entries,
    test_publisher_runtime_metadata_identifies_loaded_source_generation,
    test_published_rows_carry_the_live_run_start,
)
from test_agent_status_publisher_effort import (
    test_publish_tick_refreshes_codex_reasoning_effort,
    test_publish_tick_publishes_vibe_reasoning_effort_from_session_journal,
    test_publish_tick_prefers_vibe_launch_env_thinking_over_journal,
    test_live_effort_survives_session_recovery,
    test_restore_uses_newer_native_effort_before_next_pane_sample,
)
from test_agent_status_publisher_scroll import (
    test_ordinary_scroll_is_not_classified_as_agent_write,
    test_scroll_only_does_not_refresh_pane_last_write,
    test_real_agent_line_near_box_still_updates_activity,
    test_window_slide_agent_append_still_counts_as_write,
    test_scroll_only_keeps_done_phase_after_idle_seed,
    test_scroll_down_return_to_bottom_does_not_refresh_last_write,
    test_scroll_roundtrip_keeps_done_via_build_entries,
    test_agent_append_after_scroll_roundtrip_still_counts,
)
from test_agent_status_publisher_draft import (
    test_grok_empty_box_placeholder_is_not_draft_text,
    test_grok_placeholder_box_reports_done_not_draft,
    test_placeholder_text_typed_with_more_words_still_counts_as_draft,
    test_codex_composer_placeholders_are_not_draft_text,
    test_codex_status_footer_below_composer_keeps_one_character_threshold,
    test_restored_codex_input_preserves_lifecycle_precedence,
    test_codex_placeholder_prefix_with_real_typing_stays_a_draft,
    test_grok_labelled_box_border_is_not_draft_text,
    test_grok_idle_empty_box_reports_done_not_draft,
    test_grok_real_draft_still_reports_draft,
    test_claude_empty_box_hints_are_not_draft_text,
    test_claude_prompt_suggestion_reports_done_not_draft,
    test_wrapped_prompt_suggestion_is_still_chrome,
    test_text_resembling_a_hint_still_counts_as_draft,
    test_draft_status_stays_on_its_console_among_same_workspace_windows,
    test_active_task_draft_never_replaces_running,
    test_completion_exposes_queued_draft_and_stops_clock,
    test_advancing_footer_without_task_start_preserves_draft,
)
from test_agent_status_publisher_working import (
    test_claude_spinner_line_marks_a_turn_in_progress,
    test_claude_finished_turn_summary_is_not_in_progress,
    test_codex_working_footer_marks_a_turn_in_progress,
    test_codex_waiting_footer_marks_a_turn_in_progress,
    test_codex_footer_elapsed_uses_only_the_live_counter,
    test_grok_spinner_footer_marks_a_turn_in_progress,
    test_grok_footer_reads_every_verb_label_and_counter_shape,
    test_grok_transcript_verb_without_a_counter_is_not_in_progress,
    test_an_idle_grok_pane_is_not_in_progress,
    test_a_working_grok_terminal_publishes_a_running_run_clock,
)
from test_agent_status_publisher_goal import (
    test_codex_goal_store_marks_only_active_matching_thread,
    test_codex_goal_state_reaches_published_run,
    test_the_goal_status_line_marks_a_run_as_goal_driven,
    test_prose_mentioning_a_goal_is_not_a_goal_driven_run,
    test_a_goal_driven_terminal_publishes_the_goal_flag,
    test_a_terminal_without_a_goal_publishes_the_plain_yellow_timer,
    test_a_vibe_goal_mode_launch_publishes_an_active_goal,
    test_a_vibe_launch_without_goal_mode_keeps_the_yellow_timer,
)
from test_agent_status_publisher_accounts import (
    test_published_row_carries_the_chatgpt_account_it_was_launched_on,
    test_published_unpinned_codex_row_defaults_to_primary_account,
    test_published_direct_codex_row_carries_the_chatgpt_account_it_was_launched_on,
    test_published_direct_unpinned_codex_row_follows_selected_account,
)
from test_agent_status_publisher_worktree import (
    test_instance_rows_carry_the_grey_last_activity_age,
    test_snapshot_ages_are_rendered_against_the_snapshot_clock,
    test_instance_rows_carry_the_worktree_file_change_instant,
    test_rows_without_a_worktree_report_no_change_instant,
    test_snapshot_survives_a_failing_worktree_probe,
    test_live_entries_learn_their_worktree_from_the_registry,
    test_live_entries_resolve_tool_worktree_separately_from_launch_checkout,
    test_live_entries_resolve_antigravity_tool_worktree,
    test_session_worktree_resolution_failure_falls_back_and_logs,
    test_worktree_annotation_uses_background_behind_cache,
    test_resolved_worktree_behind_count_reaches_the_cli_time_banner,
)
from test_agent_status_publisher_install import (
    test_status_publisher_import_dependencies_are_installed,
)
from test_agent_status_publisher_timers import (
    test_codex_timer_follows_hooks_through_pane_phase_changes,
    test_codex_footer_progress_restores_terminal_and_summary_clocks,
    test_codex_resumed_turn_without_start_hook_uses_its_working_counter,
    test_codex_finished_turn_does_not_restart_from_stale_footer,
    test_a_registry_only_session_invents_no_run_clock,
    test_a_finished_run_publishes_a_frozen_clock,
    test_a_session_without_a_known_start_publishes_no_run_clock,
    test_outline_label_shows_the_run_timer_while_the_run_is_live,
    test_outline_label_returns_to_the_file_age_when_the_run_ends,
)
from test_agent_status_publisher_history import (
    test_work_history_survives_a_reboot_and_is_published,
    test_an_idle_terminal_never_writes_the_work_history,
    test_a_restored_window_publishes_its_own_session_start,
    test_the_session_start_probe_runs_once_for_the_whole_fleet,
    test_no_live_terminal_asks_tmux_for_nothing,
    test_a_restored_transcript_repaint_is_not_recorded_as_work,
    test_a_codex_restore_stays_idle_until_task_start,
    test_first_keystroke_does_not_wait_for_recent_activity_grace,
    test_dated_completion_footer_ends_stale_codex_hook,
    test_codex_history_browsing_is_not_new_agent_work,
    test_completed_footer_freezes_work_history_despite_stale_active_hook,
    test_ready_glow_ignores_startup_and_quiet_redraw_until_final_footer,
    test_native_completion_hook_triggers_glow_without_a_final_footer,
    test_confirmed_completion_survives_publisher_restart_and_footer_scroll,
    test_confirmed_completion_outlives_stale_active_hook_when_footer_hidden,
)
from test_agent_status_publisher_background import (
    test_background_status_publisher_keeps_polling_while_monitor_is_busy,
    test_effort_poll_saves_changes_while_dashboard_tick_is_blocked,
    test_draft_latency_through_isolated_tmux_and_publisher,
)
from test_agent_status_publisher_questions import (
    test_question_picker_publishes_attention_and_speaks_once,
    test_vibe_questions_respect_quiet_launch_and_prevent_false_finish,
    test_terminal_clock_freezes_through_question_and_resumes_without_wait,
)
from test_agent_status_publisher_review import (
    test_terminal_ahead_count_unions_session_worktree_commits,
    test_unedited_session_has_no_review_badge_count,
    test_review_targets_follow_only_this_sessions_edited_worktrees,
    test_antigravity_edited_transcript_populates_review_worktrees_and_unpushed,
)
from test_agent_status_publisher_antigravity import (
    test_antigravity_exhausted_model_pool_shows_rate_limited,
    test_antigravity_gemini_model_keeps_generic_window_budget,
    test_antigravity_rate_limit_uses_launch_env_model_without_observed,
    test_antigravity_rate_limited_reaches_banner_and_tile_payload,
    test_antigravity_live_pool_follows_footer_through_redraw_and_switch,
    test_antigravity_live_pool_is_per_session_and_ignores_model_mentions,
)
