"""Session-scoped prompt history extraction and popup dispatch tests.

This module is a thin facade: the checks were split into sibling modules
tests/test_session_prompt_history_common.py (shared helpers/fixtures/constants) and
tests/test_session_prompt_history_<area>.py (codex, discussion, harnesses, popup, vibe).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import json
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock
import session_prompt_history

__test__ = False

from test_session_prompt_history_common import (
    _FakeGeometry,
    _write,
    _write_vibe_session,
)
from test_session_prompt_history_codex import (
    test_codex_history_reads_only_exact_runtime_session_and_skips_tool_records,
    test_conversation_preserves_order_and_skips_codex_tool_and_context_records,
    test_codex_discussion_tracks_model_and_effort_for_each_prompt,
    test_codex_style_history_falls_back_to_user_response_items_without_events,
    test_codex_history_prefers_user_events_when_response_items_duplicate_them,
    test_codex_history_uses_typed_user_content_and_excludes_injected_instructions,
    test_codex_history_never_prints_untyped_internal_content,
    test_codex_history_drops_internal_content_when_it_is_the_only_record,
    test_codex_history_skips_internal_content_event_messages,
)
from test_session_prompt_history_discussion import (
    test_popup_shows_model_and_reasoning_effort_with_its_prompt,
    test_discussion_keeps_last_agent_message_between_user_turns,
    test_discussion_waits_for_codex_final_answer_on_active_turn,
    test_discussion_sums_completed_work_intervals_without_idle_gap,
    test_discussion_uses_singular_minute_for_short_work,
    test_discussion_does_not_infer_work_time_without_completed_interval,
    test_missing_transcript_keeps_original_prompt_without_cross_session_guess,
    test_discussion_uses_registry_creation_time_only_for_undated_initial_prompt,
)
from test_session_prompt_history_harnesses import (
    test_claude_history_excludes_tool_results,
    test_claude_discussion_waits_for_end_turn_and_keeps_text_after_thinking,
    test_grok_history_joins_user_chunks_but_not_agent_chunks,
    test_grok_discussion_waits_for_turn_completed,
    test_cline_history_uses_exact_session_messages_document,
    test_opencode_history_uses_user_text_parts_in_one_session,
)
from test_session_prompt_history_popup import (
    test_popup_passes_formatted_history_and_message_offsets_to_dialog,
    test_popup_displays_agent_and_user_turns_in_order,
    test_escape_and_close_responses_dismiss_the_history_popup_successfully,
    test_popup_size_tracks_focused_window_geometry,
    test_popup_geometry_never_exceeds_three_quarters_of_the_screen,
    test_popup_geometry_caps_at_three_quarters_of_the_screen_workarea,
    test_popup_message_layout_keeps_multiline_turns_as_one_navigation_unit,
    test_ctrl_arrows_jump_to_adjacent_messages_and_stop_at_boundaries,
    test_prompt_history_scroll_indicators_count_lines_outside_visible_region,
    test_prompt_history_scroll_indicators_report_zero_at_both_edges,
    test_prompt_history_scroll_indicators_pluralize_single_remaining_line,
    test_prompt_history_popup_refreshes_indicators_from_scroll_position,
)
from test_session_prompt_history_vibe import (
    test_vibe_goal_for_session_reads_the_goal_prefix_of_the_latest_prompt,
    test_vibe_goal_for_session_ignores_non_goal_and_non_vibe_sessions,
    test_vibe_history_reads_user_prompts_and_agent_replies_from_chunks,
    test_vibe_history_falls_back_to_copy_prompt_without_transcript,
    test_vibe_goal_for_session_uses_latest_transcript_prompt,
    test_vibe_session_model_prefers_explicit_launch_env,
    test_vibe_session_model_falls_back_to_meta_and_journal_and_config,
    test_vibe_session_model_uses_observed_model_and_saved_transcript,
    test_vibe_session_effort_prefers_explicit_launch_env,
    test_vibe_session_effort_falls_back_to_observed_meta_journal_and_config,
    test_history_model_metadata_strips_free_marker,
)
