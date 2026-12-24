"""Publish ACC-owned agent lifecycle status snapshots and drive Kitty outlines.

The tracker runs :func:`publish_agent_status_tick` in a dedicated polling
worker so process scans, log watching, and TTS cannot delay input detection.
Consumers (phrase_automation badges, other tools) read the on-disk snapshot
under ``ACC_TRACKER_STATE_DIR`` and never own outline I/O.

Snapshot shape (additive/forward-compatible)::

    {
      "updated_at": "<iso>",
      "entries": [ {key, phase, last_activity_at, last_activity_ago,
                    project_path, worktree_path, last_change_at, last_change_ago,
                    run_started_at, run_active, paused_elapsed_seconds,
                    run_token, kind, tmux_name, note_id, active_turn}, ... ],
      "by_note_id": { "<note_id>": {phase, last_activity_at, ...} },
      "by_tmux": { "<tmux_name>": { ... } }
    }
"""

from __future__ import annotations

import hashlib
import fcntl
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import agent_phase_resolve as _agent_phase_resolve_module
import kitty_outline as _kitty_outline_module
from acc_cli_windows import remember_finished_cli_windows
from acc_logging_utils import get_logger, log_call
from agent_activity_age import (
    TASK_COLORS,
    ActivityAgeBanner,
    activity_age_text,
    activity_ages_for_entries,
)
from agent_note_tags import note_tags_for_entries
from agent_task_estimation import TaskTimeHistory, attach_task_estimates, task_time_dimensions
from antigravity_status import (
    ACTIVE as ANTIGRAVITY_WORKING, antigravity_footer_model, antigravity_question_picker, read_launch_status,
)
from tracker_sessions import read_task_category, save_observed_reasoning_efforts
from agent_workflow_status import assigned_workflow_path
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    resolve_lifecycle_decision,
    require_task_start,
    strip_live_text_box_draft,
)
from opencode_status import active_goal, native_turn, sync_terminal_clocks
from agent_run_start import (
    resolve_display_run_started_at, resolve_paused_run_clock, resolve_run_started_at,
    run_phase_is_active,
)
from agent_work_history import (
    WorkHistory,
    load_work_history,
    resolve_last_worked_at,
    run_evidence_survives_startup,
)
from kitty_outline import (
    KittyOutlineSync,
    OutlineNoteInput,
    outline_notes_from_status_entries,
)
from rate_limit_timer import (
    codex_weekly_restrictions,
    is_rate_limit_error,
    provider_quota_exhausted,
    read_status as read_rate_limit_status,
    terminal_banners_for_entries,
    timer_for_kind,
    window_phase,
)
from stale_pane_monitor import (
    _agents_by_feature_key,
    capture_pane_tail,
    codex_resume_seconds,
    list_acc_tmux_session_starts,
    list_live_acc_tmux_names,
    stale_pane_message,
    pane_model_at_capacity,
)
from codex_account_instances import preferred_codex_instance, selected_instance_id
import codex_failover
from acc_daily_runtime import RuntimeLedger
from worktree_activity import newest_change_epochs
from worktree_behind import WorktreeBehindCache, compute_unpushed_commits
from session_prompt_history import CODEX_TRANSCRIPT_KINDS, vibe_goal_for_session, vibe_session_effort
from session_skills import attach_session_skills
from session_worktree import (
    latest_worktree_for_kind,
    review_commits_cache as _review_commits_cache,
    workflow_review_worktrees,
)

_worktree_behind_cache = WorktreeBehindCache()
_SESSION_WORKTREE_KINDS = frozenset(
    {"antigravity", "api", "claude", "codex", "grok", "nvidia", "openrouter", "qwen", "vibe"}
)

logger = get_logger(__name__)

SNAPSHOT_FILENAME = "agent_status_snapshot.json"
READINESS_FIELDS = (
    "ready_completed_at", "ready_run_seen", "ready_footer_last",
    "display_run_started_at", "awaiting_user_answer", "native_review", "run_clock",
    "rate_wait_active", "queued_reset_at", "model_at_capacity",
)
AWAITING_USER_ANSWER = "awaiting-user-answer"
_VIBE_INPUT_LINE = re.compile(
    r"^\s*[\u2800-\u28ff]+\s+User input required(?:…|\.\.\.)\s*\(",
    re.MULTILINE,
)
_VIBE_QUESTION_CHROME = re.compile(
    r"^\s*■\s+Asking \d+ questions?\b|^\s*│[^\n]*Enter (?:select|submit)[^\n]*Esc cancel",
    re.MULTILINE,
)
_CODEX_QUESTION_CONTROL = re.compile(r"\benter to submit (?:answer|all)\b", re.IGNORECASE)
_CLAUDE_QUESTION_CONTROL = re.compile(
    r"\benter to (?:select|submit|confirm)\b.*\besc to cancel\b", re.IGNORECASE
)
# Claude's permission dialog replaces the input box: a selected numbered option,
# then a shortcut line that ends the pane.
_CLAUDE_SELECTED_OPTION = re.compile(r"^\s*❯\s*\d+\.\s", re.MULTILINE)
_CLAUDE_CANCEL_CONTROL = re.compile(r"\besc to cancel\b", re.IGNORECASE)
_NATIVE_QUESTION_STATUS = re.compile(
    r"^\s*[│┃◦•⠋ ]*\s*(?:waiting for (?:your answer|user input)|user input required)[.!… ]*$",
    re.IGNORECASE | re.MULTILINE,
)

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['agent_status_publisher_goals', 'agent_status_publisher_runtime', 'agent_status_publisher_registry', 'agent_status_publisher_pane', 'agent_status_publisher_entry', 'agent_status_publisher_worktree', 'agent_status_publisher_poll', 'agent_status_publisher_terminal_phase', 'agent_status_publisher_quota', 'agent_status_publisher_run_record', 'agent_status_publisher_entries', 'agent_status_publisher_phases', 'agent_status_publisher_snapshot', 'agent_status_publisher_outline', 'agent_status_publisher_status_bar', 'agent_status_publisher_announce', 'agent_status_publisher_readiness', 'agent_status_publisher_rate_actions', 'agent_status_publisher_tick', 'agent_status_publisher_watch', 'agent_status_publisher_background'])


