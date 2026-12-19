"""Checks for CLI window identifiers.

Coverage inventory:
- success: each given window receives one stable instance id
- success: the distinguished current window is included
- success: note id wins over the tmux name
- boundary: an empty window list yields no identifiers
- rejection: a mapping with no note, tmux, or key is not given a fake id
- success: in-progress windows retain permanent IDs, including the current one
- success: finished windows retain reserved display IDs
- success: the helper paint path places a white unfilled number at the CX banner's right edge
- success: the window-id glyph does not use a ParentRelative background
- success: glyph ink packs only bright digit pixels, LSB first
- rejection: black and titlebar gray are not treated as digit ink
- rejection: a missing or negative display id is not painted
- success: the per-workspace badge stays 1-based while display ids are global
- success: published cli window ids match the assigned numbers
- success: a DONE outline is marked not in progress and a running one is
- success: a DONE instance id is merged into ACC_CLI_WINDOW_DONE
- rejection: a running window is not recorded finished
- success: an in-progress window that leaves the live set is recorded finished
- rejection: pytest without ACC_CLI_WINDOW_ENV_FILE does not rewrite the user env file
- success: a quoted instance id round-trips and other export lines stay
- success: acc w 2,4 exits 0 when those instances are already recorded done
- rejection: a selector that is not an id list, a missing id, or an unfinished id exits 1
- rejection: acc w with a missing or extra selector is rejected by the dispatcher

This module is a thin facade: the checks were split into sibling modules
tests/test_acc_cli_windows_common.py (shared helpers/fixtures/constants) and
tests/test_acc_cli_windows_<area>.py (identifiers, paint, done_records, wait).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
from acc_cli_windows import assign_in_progress_ids, identify_cli_windows

__test__ = False

from test_acc_cli_windows_common import _publish_display_ids
from test_acc_cli_windows_identifiers import (
    test_each_cli_window_receives_one_identifier,
    test_current_window_is_identified,
    test_identifier_prefers_note_id,
    test_identifier_falls_back_to_tmux_name,
    test_empty_windows_have_no_identifiers,
    test_in_progress_windows_keep_reserved_ids_including_current,
    test_finished_windows_are_omitted_from_active_results,
    test_present_windows_are_numbered_including_idle_ones,
    test_idle_displayed_id_is_not_a_wait_target,
    test_blank_window_is_not_given_a_fake_identifier,
    test_missing_display_id_is_not_painted,
    test_workspace_badge_stays_separate_from_global_display_ids,
    test_published_ids_match_the_assigned_numbers,
    test_done_outline_is_excluded_from_the_progress_map,
)
from test_acc_cli_windows_paint import (
    test_window_id_paint_is_white_beside_the_cx_indicator,
    test_window_id_glyph_clips_to_white_digits,
)
from test_acc_cli_windows_done_records import (
    test_installers_copy_the_cli_window_module,
    test_done_instance_is_recorded_once_and_keeps_other_env_lines,
    test_running_window_is_not_recorded_done,
    test_vanished_in_progress_window_is_recorded_done,
    test_pytest_guard_does_not_touch_the_user_env_file,
)
from test_acc_cli_windows_wait import (
    test_id_selector_parses_two_and_four,
    test_acc_w_exits_zero_only_when_selected_instances_are_done,
    test_wait_follows_the_snapshotted_instance_not_a_reused_display_id,
    test_all_and_workspace_range_wait_for_matching_in_progress_windows,
    test_acc_w_command_continues_only_for_finished_ids,
    test_acc_w_blocks_following_shell_command_until_all_selected_finish,
)
