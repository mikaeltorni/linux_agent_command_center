"""Tests for ACC-owned Kitty outline color/plan builders.

This module is a thin facade: the checks were split into sibling modules
tests/test_kitty_outline_common.py (shared helpers/fixtures/constants) and
tests/test_kitty_outline_<area>.py (colors, commands, place, frame_host, banners, corners, indexes, titlebar, tags, workflow, glow, misc_paint).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from acc_window_index import read_window_index, window_index_path
from kitty_outline import AGENT_PHASE_BADGE_COLORS, FOCUSED_OUTLINE_HEX, RATE_LIMIT_OUTLINE_HEX, TITLEBAR_BUTTON_ZONE_PX, active_x11_window_id, KittyOutlineSync, KittyOutlineTarget, OutlineNoteInput, OutlinePlaceKey, banner_box_x, build_frame_age_line, build_frame_tags_line, build_outline_commands, build_outline_spec, outline_notes_from_status_entries, outline_place_needed, plan_outline_sync, rate_limited_outline_ids, resolve_outline_color, titlebar_button_zone_px
from kitty_outline_helper import BANNER_PAD_X, INDEX_BADGE_GAP_X, TAGS_GAP_X, AgeSpec, BannerSpec, FrameSpec, IndexSpec, MonitorRect, OutlineFrameHost, OutlineHelperApp, TagsSpec, TerminalBannerHost

__test__ = False

from test_kitty_outline_common import (
    _age_banner_with_mock_display,
    _banner_with_mock_display,
    _done_place_key,
    _host_with_mock_display,
    _index_badge_with_mock_display,
    _prepare_corner_labels,
)
from test_kitty_outline_colors import (
    test_resolve_outline_color_phase_beats_project,
    test_resolve_outline_color_changes_with_each_status_phase,
    test_resolve_outline_color_uses_project_when_phase_missing,
    test_resolve_outline_color_rate_limit_beats_every_phase,
    test_focused_outline_uses_teal_even_when_agent_is_rate_limited,
    test_active_x11_window_id_reads_and_validates_root_property,
    test_rate_limited_outline_ids_reads_the_banner_limit_flag,
    test_sync_paints_rate_limited_terminals_red_on_both_surfaces,
    test_sync_marks_only_the_focused_in_progress_window_teal,
    test_sync_hides_native_done_border_but_keeps_primary_green_outline,
)
from test_kitty_outline_commands import (
    test_build_outline_commands_edge_only_no_geometry,
    test_hide_outline_commands_clear_only_native_border_color,
    test_plan_outline_sync_phase_update_and_clear,
    test_outline_notes_from_status_entries_prefers_note_id,
)
from test_kitty_outline_place import (
    test_outline_place_needed_skips_identical_successive_frame_and_color,
    test_outline_place_needed_applies_first_show,
    test_outline_place_needed_applies_on_color_change,
    test_outline_place_needed_applies_on_geometry_change,
    test_outline_place_needed_applies_on_parent_or_thickness_change,
)
from test_kitty_outline_frame_host import (
    test_outline_frame_host_place_skips_x11_when_unchanged,
    test_outline_frame_host_place_redraws_when_color_or_geometry_changes,
    test_outline_frame_host_place_recreates_stale_strip_before_cached_skip,
)
from test_kitty_outline_banners import (
    test_rate_limit_banner_sits_in_the_top_left_corner,
    test_rate_limit_banner_stays_left_when_the_terminal_is_wide,
    test_activity_age_label_clears_the_window_control_buttons,
    test_activity_age_label_tracks_the_right_edge_of_a_wider_terminal,
    test_activity_age_label_never_overlaps_the_top_left_banner,
    test_activity_age_label_renders_the_notes_app_token,
    test_age_label_is_hidden_without_a_known_activity_instant,
)
from test_kitty_outline_corners import (
    test_banner_box_x_places_each_corner,
    test_banner_box_x_indents_left_labels_past_the_number_badge,
    test_index_badge_shows_the_plain_number_in_the_top_left_corner,
    test_place_returns_zero_width_when_nothing_is_shown,
    test_frame_host_indents_the_cx_banner_past_the_badge_with_a_gap,
    test_frame_host_without_a_badge_leaves_the_banner_in_the_corner,
)
from test_kitty_outline_indexes import (
    test_apply_indexes_numbers_each_workspace_from_live_samples,
    test_apply_indexes_clears_the_badge_for_unmeasurable_frames,
    test_apply_indexes_publishes_the_numbering_for_the_focus_hotkeys,
    test_apply_indexes_numbers_the_left_stack_before_the_right_monitor,
    test_apply_indexes_without_a_layout_keeps_one_global_grid,
    test_apply_indexes_rewrites_the_published_file_only_on_change,
)
from test_kitty_outline_titlebar import (
    test_titlebar_button_zone_is_configurable_and_fails_safe,
    test_age_protocol_line_carries_only_the_absolute_instant,
    test_age_protocol_line_marks_a_live_run_timer,
    test_helper_reads_the_run_mode_from_an_age_line,
    test_waiting_reset_age_protocol_ticks_negative_countdown,
    test_helper_applies_an_age_line_that_arrives_before_its_frame,
    test_frame_client_writes_each_age_once_until_it_changes,
)
from test_kitty_outline_tags import (
    test_frame_host_places_tags_box_left_of_age_with_a_gap,
    test_empty_tags_spec_takes_no_width_and_leaves_age_unmoved,
    test_tags_protocol_line_carries_the_joined_display_names,
    test_helper_applies_a_tags_line_that_arrives_before_its_frame,
    test_frame_client_writes_each_tags_line_once_until_it_changes,
)
from test_kitty_outline_workflow import (
    test_workflow_stage_parser_reads_the_active_row,
    test_workflow_stage_panel_is_below_the_titlebar_controls,
    test_workflow_protocol_carries_only_a_project_path,
    test_workflow_project_is_remembered_before_its_frame,
    test_workflow_progress_colors_completed_active_and_pending_phases,
    test_workflow_bar_has_compact_height_instead_of_a_checklist,
    test_workflow_panel_reloads_the_agents_edited_plan,
)
from test_kitty_outline_glow import (
    test_ready_glow_is_once_per_completion_and_acknowledged_by_focus,
    test_old_or_selected_completion_does_not_start_glowing,
    test_ready_glow_updates_opacity_without_remapping_and_restores_green,
    test_ready_glow_has_visible_pixel_contrast_without_remapping,
    test_focused_pulse_survives_upsert_without_completion_marker,
    test_completion_identity_is_carried_by_frame_protocol_and_fingerprint,
    test_helper_reads_completion_identity_from_optional_upsert_field,
    test_glow_received_while_hidden_waits_for_first_visible_sample,
    test_unread_glow_and_focus_acknowledgement_survive_helper_restart,
    test_ready_glow_journal_writes_only_on_state_transitions,
    test_green_glow_is_blended_into_real_border_pixels,
    test_ready_glow_pulses_from_done_green_to_bright_green,
    test_x11_glow_paints_inward_on_each_edge_without_remapping,
    test_interrupted_red_edges_remain_visible_inside_focused_selector,
)
from test_kitty_outline_misc_paint import (
    test_behind_age_protocol_roundtrip_and_legacy_support,
    test_workflow_progress_paints_real_colored_rectangles,
    test_titlebar_paints_checkout_counts_left_of_the_clock,
    test_completed_question_box_toggles_details_from_x11_click,
    test_age_box_is_clickable_for_review_only_when_unpushed_commits_exist,
)
