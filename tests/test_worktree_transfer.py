"""Tests for ACC worktree-transfer pure builders and prepare_transfer_plan.

This module is a thin facade: the checks were split into sibling modules
tests/test_worktree_transfer_common.py (shared helpers/fixtures/constants) and
tests/test_worktree_transfer_<area>.py (transcript, prompt, plan, cli, menu, window).
pytest collects the tests from the sibling modules; __test__ = False below
keeps this facade from double-collecting the re-exported names while every
original name stays importable from here.
"""

from __future__ import annotations
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
import pytest
from worktree_transfer import TRANSFER_READ_HISTORY_INSTRUCTION, TRANSFER_USER_INSTRUCTION_HEADER, TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE, build_transfer_prompt, capture_session_transcript, harness_kind, prepare_transfer_plan, transfer_launch_allowed, write_transfer_transcript

__test__ = False

from test_worktree_transfer_transcript import (
    test_capture_session_transcript_reads_every_pane_from_oldest_history,
    test_capture_session_transcript_falls_back_to_direct_target,
    test_write_transfer_transcript,
    test_concurrent_transfers_in_same_worktree_keep_distinct_transcripts,
)
from test_worktree_transfer_prompt import (
    test_build_transfer_prompt_worktree_and_user_text,
    test_build_transfer_prompt_empty_free_text_reads_history,
    test_build_transfer_prompt_requires_receiver_to_close_source_with_tool,
)
from test_worktree_transfer_plan import (
    test_transfer_launch_allowed_rules,
    test_prepare_transfer_plan_dry_run_with_prompt,
    test_prepare_transfer_plan_fails_missing_worktree,
    test_prepare_transfer_plan_fails_empty_prompt_without_transcript,
    test_prepare_transfer_plan_packages_transcript,
    test_prepare_transfer_plan_compact_requires_body,
    test_prepare_transfer_plan_compact_success,
    test_prepare_transfer_plan_compacts_even_with_free_text,
    test_prepare_transfer_plan_uses_default_compactor_hook,
)
from test_worktree_transfer_cli import (
    test_harness_kind_mapping,
    test_cli_parser_accepts_transfer_dry_run,
    test_cli_parser_accepts_source_session_without_explicit_worktree,
    test_source_transfer_exports_receiver_close_authorization,
    test_failed_transfer_launch_does_not_retarget_linked_note,
    test_source_transfer_discards_inherited_agent_identity,
    test_agent_metadata_persists_transfer_source,
)
from test_worktree_transfer_menu import (
    test_transfer_menu_reuses_shared_harness_catalog,
    test_transfer_account_options_do_not_display_account_email,
    test_transfer_model_options_use_shared_provider_catalogs,
    test_transfer_effort_options_follow_provider_and_model_limits,
)
from test_worktree_transfer_window import (
    test_transfer_window_uses_desktop_picker_before_launch,
    test_focused_transfer_quota_markup_uses_shared_gradient,
    test_transfer_window_ignores_duplicate_until_closed,
    test_transfer_window_refuses_unknown_title,
    test_transfer_window_reopens_after_receiver_console_detaches,
    test_copy_window_exports_transfer_prompt_without_launching,
    test_copy_window_refuses_unknown_title,
    test_desktop_window_action_resolves_only_the_supplied_session,
    test_desktop_antigravity_tier,
)
