"""Public checks for the AFK status indicator.

This module is a thin facade: the checks were split into sibling modules
tests/test_afk_indicator_common.py (shared helpers/fixtures/constants) and
tests/test_afk_indicator_<area>.py (cli, visibility, cards, rate_limits, workflow, labels, activity, media, rendering, manual, hotkey).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

__test__ = False

from test_afk_indicator_common import (
    SCRIPT,
    _ManualCanvas,
    _ManualWindow,
    _bg_canvas_spy,
    _load_afk_module,
    _load_indicator_with_stubbed_tk,
    _status_launcher,
    isolate_display_session,
)
from test_afk_indicator_cli import (
    test_status_snapshot_is_visible,
    test_missing_snapshot_is_explained,
    test_installer_lists_selectable_default_component,
    test_installer_uses_the_interpreter_it_checks,
    test_afk_time_command_and_help,
    test_afk_time_muted_override,
    test_environment_command_registry_updates_help,
    test_afk_time_does_not_print_unrelated_settings,
    test_primary_monitor_geometry,
    test_short_afk_command_and_help,
    test_setting_shorthands_forward_to_existing_controls,
    test_short_commands_are_installed_as_frontends,
    test_afk_installer_bundles_provider_logos,
    test_installer_reports_missing_x11_media_tools_without_sudo,
)
from test_afk_indicator_visibility import (
    test_idle_window_appears_and_hides,
    test_status_contains_published_context,
    test_watcher_tracks_primary_monitor_changes,
    test_visibility_follows_running_agents_while_idle,
    test_missing_or_invalid_status_keeps_window_hidden,
    test_grabbed_input_resets_idle_until_timeout,
    test_media_activity_does_not_hide_visible_indicator,
    test_media_arriving_during_idle_query_keeps_window_visible,
    test_delayed_media_notification_does_not_flash_display,
    test_mouse_wakes_after_media_that_did_not_reset_desktop,
    test_media_timestamp_matches_idle_reset_after_poll_delay,
    test_standalone_desktop_media_does_not_dismiss,
    test_desktop_media_monitor_uses_raw_event_time,
    test_desktop_observer_selects_master_keyboard,
    test_desktop_media_drain_is_bounded_under_continuous_input,
    test_desktop_media_monitor_limits_incomplete_line,
    test_stale_delayed_media_does_not_mask_mouse_wake,
    test_afk_wake_restores_reconnected_primary,
)
from test_afk_indicator_cards import (
    test_watcher_draws_detailed_agent_cards,
    test_watcher_draws_category_badges_on_agent_cards,
    test_workspace_cards_fit_the_primary_display,
    test_watcher_shows_only_running_sessions,
    test_watcher_empty_state_when_all_sessions_finished,
    test_session_cards_are_compact_and_preserve_details,
    test_afk_card_shows_active_session_context,
    test_running_cards_show_matching_provider_logos,
    test_long_card_text_stays_inside_its_column,
    test_internal_session_id_is_not_visible_in_running_cards,
    test_daily_activity_is_pinned_for_sparse_and_crowded_sessions,
    test_crowded_afk_cards_cycle_behind_pinned_activity,
    test_afk_overflowing_cards_are_never_sliced_at_viewport_edges,
    test_afk_cards_use_available_vertical_space,
    test_workspace_sorted_cards_share_rows,
    test_waiting_cards_start_a_spaced_group_below_active_cards,
    test_question_cards_pulse_above_running_and_scheduled_sessions,
    test_afk_watcher_stays_visible_for_an_unanswered_question,
    test_card_at_and_focus_agent_argv,
    test_draw_dashboard_returns_clickable_card_regions,
    test_dashboard_pins_questions_while_other_cards_page,
)
from test_afk_indicator_rate_limits import (
    test_afk_watcher_displays_codex_rate_status,
    test_afk_shows_observed_rate_for_each_running_codex_account,
    test_afk_estimated_rate_time_shares_each_instance_row,
    test_afk_forecasts_are_visible_without_hover,
    test_afk_explains_missing_codex_limits,
    test_limit_forecasts_show_local_time_color_and_reset_difference,
    test_projected_limit_line_shows_countdown_timer_in_panel_format,
    test_afk_hides_unmeasured_and_expired_limit_projections,
    test_afk_shows_both_reset_times_and_missing_values,
    test_reset_label_format_follows_remaining_distance,
    test_limit_windows_share_each_account_row,
    test_multiple_codex_instances_use_bottom_bar_labels_and_colors,
    test_pro_account_displays_weekly_forecast_without_five_hour_window,
    test_weekly_forecast_is_only_shown_for_pro_per_account,
    test_afk_reset_countdown_ticks_in_real_time,
    test_afk_hides_forecast_when_displayed_remaining_is_zero,
    test_afk_dashboard_shows_vibe_monthly_line_like_codex,
    test_afk_dashboard_shows_antigravity_quota_windows,
    test_afk_dashboard_vibe_line_shows_rate_estimation,
    test_afk_antigravity_row_shows_estimated_rate_time_on_same_row,
)
from test_afk_indicator_workflow import (
    test_watcher_shows_workflow_progress_and_estimated_time,
    test_progress_rejects_unusable_published_estimates,
    test_afk_workflow_bar_matches_terminal_segments,
    test_afk_shows_neutral_bar_while_plan_is_unavailable,
    test_afk_bar_distinguishes_phase_and_feature_boundaries,
    test_dense_workflow_segments_remain_inside_track,
    test_progress_fills_card_and_details_align_right,
)
from test_afk_indicator_labels import (
    test_watcher_uses_actual_model_instead_of_spoken_name,
    test_model_label_fallbacks,
    test_afk_cards_display_gpt_6_3_astra,
    test_watcher_shows_elapsed_run_time_without_last_activity,
    test_elapsed_run_time_handles_invalid_and_future_values,
    test_afk_shows_reasoning_effort_with_distinct_colors,
    test_afk_shows_queued_resume_but_not_ordinary_idle,
    test_afk_context_uses_color_without_goal_or_prompt_prefix,
    test_afk_effort_sits_immediately_after_model_before_branch,
    test_afk_effort_remains_visible_with_long_model,
    test_afk_context_compacts_numbered_image_paths,
    test_afk_shows_current_model_capacity_banner,
    test_vibe_session_models_resolve_for_afk_cards,
    test_afk_shows_vibe_reasoning_effort_from_session_journal,
)
from test_afk_indicator_activity import (
    test_afk_shows_shared_daily_activity_at_bottom,
    test_afk_presence_line_matches_discord_overlay_format,
    test_afk_presence_falls_back_to_activity_and_sampled_runtime,
    test_draw_daily_activity_renders_presence_line_or_commits_heading,
    test_afk_daily_activity_shows_red_redstar_beside_star,
    test_afk_week_headers_show_smaller_centered_day_month_date,
    test_afk_daily_and_weekly_token_totals_use_billions,
    test_activity_token_labels_at_magnitude_boundaries,
    test_draw_daily_activity_records_hoverable_day_cells,
    test_day_cell_at_hit_tests_cell_boxes,
    test_harness_day_breakdown_splits_commits_by_runtime_share,
    test_star_day_details_names_actors_per_repo,
    test_day_detail_lines_compose_popup_content,
    test_day_motion_handler_shows_instant_half_opacity_popup,
    test_reanchor_day_popup_hides_when_cell_disappears,
)
from test_afk_indicator_media import (
    test_afk_heading_shows_playing_spotify_track,
    test_spotify_playback_query_accepts_only_playing_song,
    test_afk_heading_shows_no_song_when_spotify_is_idle,
    test_afk_shows_spotify_artists_and_title_from_mpris,
    test_spotify_artist_metadata_handles_escaping_and_absence,
    test_spotify_playback_title_throttles_unless_forced,
    test_manual_show_first_frame_has_current_song,
    test_watch_polls_spotify_continuously_and_forces_on_media,
    test_opening_afk_window_forces_spotify_refresh,
)
from test_afk_indicator_rendering import (
    test_dashboard_clock_is_large_right_aligned_and_updates,
    test_provider_logo_is_centered_on_title_at_multiple_scales,
    test_afk_header_reclaims_space_below_clock,
    test_afk_smooth_text_renders_antialiased_transparent_png,
    test_smooth_dashboard_draws_all_text_with_real_canvas,
)
from test_afk_indicator_manual import (
    test_manual_show_opens_without_idle_until_clicked_away,
    test_manual_show_maps_a_readable_first_frame,
    test_manual_card_click_focuses_agent_like_taskbar,
    test_watch_mode_still_hides_on_activity_and_keeps_cards_clickable,
    test_manual_show_uses_a_slightly_different_background,
    test_automatic_idle_show_keeps_the_base_background,
    test_draw_dashboard_paints_the_manual_background_when_requested,
    test_afk_screensaver_delay_is_independent_of_standby,
    test_afk_display_standby,
    test_afk_watch_uses_current_output_mute_delay,
)
from test_afk_indicator_hotkey import (
    test_status_hotkey_reuses_preloaded_watcher,
    test_hotkey_takes_and_releases_real_x11_focus,
)
