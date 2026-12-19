#!/usr/bin/env python3
"""Tests for resolving a resumed agent session's active Git worktree.

This module is a thin facade: the checks were split into sibling modules
tests/test_session_worktree_common.py (shared helpers/fixtures/constants) and
tests/test_session_worktree_<area>.py (marks, latest, claude, restore, validation, grok, codex_titles, vibe, antigravity).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import json
import subprocess
from pathlib import Path
import pytest
import session_worktree
import tracker_sessions

__test__ = False

from test_session_worktree_common import (
    _add_worktree,
    _codex_apply_patch_record,
    _codex_exec_command_record,
    _codex_exec_output_record,
    _codex_title_entry,
    _git,
    _grok_tool_call,
    _nested_instance_worktree,
    _other_repo_with_worktree,
    _repo_with_worktree,
    _write_antigravity_transcript,
    _write_codex_rollout,
    _write_codex_workdir_rollout,
    _write_vibe_transcripts,
)
from test_session_worktree_marks import (
    test_worktree_count_mark_requires_two_linked_roots,
    test_session_remembers_all_tool_worktrees_across_repositories,
    test_one_worktree_session_has_no_count_mark,
    test_main_checkout_session_has_no_count_mark,
    test_linked_worktree_list_names_each_repo_and_worktree,
    test_linked_worktree_list_does_not_invent_rows,
)
from test_session_worktree_latest import (
    test_latest_worktree_uses_latest_tool_call_directory,
    test_latest_worktree_falls_back_to_project_when_no_linked_worktree,
    test_first_real_codex_log_gets_full_scan_after_early_empty_lookup,
    test_latest_worktree_for_kind_grok_uses_validated_history_paths,
    test_latest_worktree_for_kind_ignores_unrelated_path_mentions,
    test_latest_worktree_prefers_non_main_over_later_main_paths,
    test_latest_worktree_for_kind_grok_prefers_frequent_non_main,
    test_grok_ignores_worktree_paths_in_tool_output,
    test_codex_workdir_can_select_sibling_repository_worktree,
)
from test_session_worktree_claude import (
    test_latest_worktree_for_kind_claude_uses_transcript_cwd,
    test_claude_tool_target_selects_worktree_when_record_cwd_stays_main,
    test_claude_cold_scan_reads_worktree_evidence_before_tail_window,
    test_claude_cold_scan_prefers_latest_linked_tool_target,
    test_claude_linked_worktree_title_unaffected_by_grok_parent_climb,
)
from test_session_worktree_restore import (
    test_codex_restore_command_selects_default_project_explicitly,
    test_session_restore_context_ignores_stale_codex_worktree,
)
from test_session_worktree_validation import (
    test_linked_worktree_root_rejects_non_worktree_git_file,
    test_linked_worktree_root_skips_unreadable_git_marker,
    test_scan_survives_unreadable_docker_git_and_keeps_real_worktree,
)
from test_session_worktree_grok import (
    test_grok_subagent_runtime_id_climbs_to_parent_worktree,
    test_grok_subagent_title_uses_parent_worktree_basename,
    test_grok_main_checkout_only_stays_no_worktree,
)
from test_session_worktree_codex_titles import (
    test_worktree_launch_keeps_assignment_after_pane_moves_to_main,
    test_codex_cmd_nested_worktree_selects_title_when_workdir_stays_launch,
    test_codex_main_checkout_cmd_and_workdir_stay_no_worktree,
    test_codex_tool_output_worktree_listing_does_not_select_title,
)
from test_session_worktree_vibe import (
    test_latest_worktree_for_kind_vibe_scans_journal_and_chunks,
    test_latest_worktree_for_kind_vibe_falls_back_to_main_checkout,
    test_vibe_session_window_title_uses_linked_worktree,
)
from test_session_worktree_antigravity import (
    test_latest_worktree_for_kind_antigravity_scans_transcript_tool_calls,
    test_latest_worktree_for_kind_antigravity_compact_fallback_and_validation,
    test_antigravity_session_window_title_and_live_rescan,
    test_workflow_review_worktrees_antigravity_transcript_edit_fallback,
)
