"""Tests for the provider-grouped model status bar payload.

This module is a thin facade: the checks were split into sibling modules
tests/test_acc_model_status_bar_common.py (shared helpers/fixtures/constants) and
tests/test_acc_model_status_bar_<area>.py (payload, roundtrip, render, workspace, context, worktrees, vibe).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from acc_model_status_bar import PAYLOAD_FILENAME, build_model_status_payload, empty_payload, format_agent_phase_label, git_branch, payload_path, provider_meta, publish_model_status, read_model_status_payload, registered_codex_instance_count, render_plain, write_model_status_payload
from agent_activity_age import format_run_timer

__test__ = False

from test_acc_model_status_bar_common import (
    NOW,
    _codex_multi_worktree_rows,
    _notes_document,
    _registry_rows,
    _status_rows,
    _workspace_registry_rows,
    isolate_project_metadata,
)
from test_acc_model_status_bar_payload import (
    test_payload_marks_multiple_session_worktrees,
    test_payload_omits_mark_for_one_worktree_session,
    test_payload_groups_by_provider_and_counts_running,
    test_agent_row_prefers_live_observed_model_over_launch_env,
    test_agent_row_falls_back_to_project_name_and_registry_path,
    test_done_row_publishes_stable_completion_time,
    test_agent_row_publishes_only_confirmed_ready_identity,
    test_codex_account_identity_is_published_only_for_codex,
    test_codex_account_identity_uses_pinned_launch_env_when_status_lacks_it,
    test_codex_account_count_reads_registry_without_seeding,
    test_worktree_probe_overrides_registry_path,
    test_entries_expose_as_dict_are_normalized,
    test_rows_without_kind_are_skipped,
    test_unknown_provider_gets_generic_icon,
    test_antigravity_provider_uses_antigravity_symbolic_icon,
    test_git_branch_reads_worktree_pointer,
)
from test_acc_model_status_bar_roundtrip import (
    test_publish_and_read_round_trip,
    test_published_menu_identity_selects_exact_window,
    test_payload_without_window_identity_is_not_selectable,
    test_read_missing_or_corrupt_payload_returns_empty,
    test_payload_path_defaults_to_state_dir,
    test_write_payload_is_atomic_and_stable,
    test_publisher_tick_writes_payload,
    test_publisher_tick_survives_payload_failure,
)
from test_acc_model_status_bar_render import (
    test_render_plain_lists_providers_and_agents,
    test_render_plain_lists_only_harnesses_with_minute_activity,
    test_known_providers_have_distinct_icons,
)
from test_acc_model_status_bar_workspace import (
    test_canonical_repo_path_maps_worktree_back_to_checkout,
    test_resolve_workspace_matches_ancestors_and_worktrees,
    test_payload_tags_agents_with_notes_project_metadata,
    test_workspace_map_is_cached_until_the_notes_file_changes,
    test_workspace_map_survives_a_missing_or_broken_notes_file,
)
from test_acc_model_status_bar_context import (
    test_live_row_publishes_run_started_at_and_plain_clock,
    test_model_row_carries_goal_state_for_panel_timer,
    test_idle_row_plain_render_keeps_phase_word,
    test_publish_task_rename_pushes_title_and_category_immediately,
    test_vibe_idle_status_outlasts_an_older_workflow_request,
    test_task_progress_uses_each_sessions_launch_plan,
    test_progress_survives_quiet_done_estimate_then_disappears_on_confirmed_finish,
    test_invalid_session_plan_path_uses_legacy_launch_project,
    test_missing_plan_shows_awaiting_track_without_inventing_progress,
    test_task_menu_segments_follow_measured_phase_actions,
    test_task_menu_count_matches_phase_caption_without_phase_name,
    test_active_context_uses_exact_goal_or_latest_human_prompt,
    test_published_context_compacts_image_tags_and_paths,
    test_active_goal_uses_default_codex_home_when_not_overridden,
    test_plain_prompt_replaces_completed_goal_in_published_context,
    test_vibe_goal_mode_prompt_is_presented_as_an_active_goal,
)
from test_acc_model_status_bar_worktrees import (
    test_vibe_native_attachments_render_on_the_afk_card,
    test_payload_lists_vibe_session_worktrees_from_transcript,
    test_payload_lists_antigravity_session_worktrees_from_transcript,
    test_antigravity_row_displays_transcript_worktree_and_branch,
    test_codex_row_displays_transcript_worktree_branch_without_probe,
    test_display_worktree_prefers_live_linked_pane_over_transcript,
    test_display_worktree_main_pane_does_not_mask_transcript,
    test_display_worktree_falls_back_to_project_path_without_runtime_id,
)
from test_acc_model_status_bar_vibe import (
    test_dock_payload_uses_dotted_model_version,
    test_vibe_agent_rows_publish_the_session_model,
    test_vibe_bar_row_publishes_session_reasoning_effort,
    test_vibe_bar_row_keeps_snapshot_effort_over_session,
)
