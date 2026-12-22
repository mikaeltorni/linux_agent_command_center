#!/usr/bin/env python3
"""Agent session registry and tmux-wrap helpers for Agent Command Center.

Persists launched agent runs as attachable tmux sessions under
``ACC_TRACKER_STATE_DIR/sessions/registry.json``. The registry stores the
OpenRouter-generated prompt summary (from the feature-label cache), project path,
agent kind, tmux session name, and open/attach timestamps.

Usage (via codex-agent-tracker):
    agent-command-center sessions list --plain
    agent-command-center sessions browse
    agent-command-center sessions attach <session-id>
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import select
import shlex
import shutil
import sqlite3
import subprocess
import sys
import termios
import time
import tty
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from acc_logging_utils import get_logger, log_call
from agent_model_catalog import CODEX_STATUS_EFFORTS, model_specs
from acc_workspace_placement import (
    current_window_id,
    current_window_wm_class,
    default_placement_monitor,
    place_terminal_process,
    resolve_project_placement,
    schedule_terminal_placement,
    schedule_window_placement,
)
from acc_session_monitors import read_monitor_layout, remember_session_monitors, saved_monitor_target
from acc_window_icons import ensure_provider_window_icon, window_can_attach_in_place
from openrouter_key import fallback_session_label
from rate_limit_timer import gradient_rgb
from session_worktree import (
    latest_codex_effort_checkpoint,
    latest_worktree_for_kind,
    linked_worktrees_for_kind,
    linked_worktree_root,
    workflow_review_worktrees,
    vibe_projection_checkpoint,
    with_worktree_count_mark,
)
from tracker_project_context import (
    build_window_title,
    clean_title_prompt,
    default_project_root,
    prompt_title_with_git_context,
    window_title_description,
)

logger = get_logger(__name__)

SESSION_KINDS = frozenset(
    {"codex", "claude", "cline", "qwen", "api", "grok", "openrouter", "nvidia", "opencode", "vibe", "antigravity"}
)
# Kinds wrapped in a dedicated detached ``acc-*`` tmux session at launch time.
# Keep this aligned with SESSION_KINDS so front-ends and native wrappers share
# one worktree-preserving launch path, including Grok's interactive TUI.
TMUX_WRAP_KINDS = SESSION_KINDS
CODEX_STYLE_RESUME_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia", "api"})
# Agent kinds whose transcripts expose a live cwd/worktree outside Codex
# rollouts (Claude Code per-record ``cwd``, Grok history absolute paths, Vibe
# journal/chunk tool-call arguments, Antigravity transcript tool_calls args).
TRANSCRIPT_WORKTREE_KINDS = frozenset({"claude", "grok", "vibe", "antigravity"})
# Codex-style kinds whose native launcher wrapper already injects its own
# ``-m <model>`` (and provider/config flags) on every invocation. Re-adding the
# model to their resume argv makes the underlying ``codex`` CLI see ``--model``
# twice and abort with "the argument '--model <MODEL>' cannot be used multiple
# times". Plain ``codex`` is intentionally excluded: its wrapper execs the raw
# CLI with no injected model, so its resume argv must still carry ``-m``.
LAUNCHER_MODEL_KINDS = frozenset({"qwen", "openrouter", "nvidia", "api"})
BOOT_CONTINUATION_PROMPT = (
    "Continue the interrupted work in this conversation. Use the existing workflow plan "
    "and check the current state before repeating any action."
)
# Only the compatibility project-wide label expires. A keyed label belongs to
# one launch session and remains its authoritative initialization title.
FEATURE_LABEL_TTL_SECONDS = 2 * 60 * 60
TITLE_PENDING_SUMMARY = "Task"
# How often the monitor re-asserts full Kitty/tmux titles on live sessions.
# Frequent enough to catch worktree moves; cheap when the composed title is
# unchanged (compare-then-skip).
TITLE_RESCAN_INTERVAL_SECONDS = 5.0
# tmux has no unlimited history value: use its maximum accepted line count.
# Set this before pane creation, when tmux allocates the history buffer.
SESSION_HISTORY_LIMIT = 2_147_483_647
# Persisted only on a transfer receiver. The close tool reads it from the
# caller's own registry row instead of accepting an arbitrary session argument.
ACC_TRANSFER_SOURCE_TMUX_ENV = "ACC_TRANSFER_SOURCE_TMUX"
# Reserved registry tag applied by ACC itself to receiver sessions. It is kept
# separate from Phrase Automation's user tags and cannot be supplied through a
# launcher flag.
TRANSFER_SESSION_TAG = "context-transfer"
# Reserved registry tag applied to the old/source session after its receiver
# tmux is live. The spelling intentionally matches the user-facing workflow.
TRANSFERRED_SOURCE_SESSION_TAG = "trasfered"
REGISTRY_NAME = "sessions/registry.json"
REGISTRY_LOCK_NAME = "sessions/registry.lock"
TRUTHY = frozenset({"1", "true", "yes", "y", "on"})
KBW_IN_PROGRESS_NOTE_ID_ENV = (
    "KBW_IN_PROGRESS_NOTE_ID"
)
KBW_NOTES_FILE_ENV = "KBW_NOTES_FILE"


class PruneNoCurrentSession(RuntimeError):
    """Raised when prune cannot identify which wrapped session to keep."""
_LAUNCH_ARG_SKIP = frozenset(
    {
        "resume",
        "continue",
        "--continue",
        "--resume",
        "--single",
        "-i",
        "--id",
        "--all",
        "--yolo",
        "--permission-mode",
        "bypassPermissions",
        "--auto",
        "--prompt",
        "--session-id",
        "--variant",
        "--session",
    }
)
_CLAUDE_RESUME_FLAGS = frozenset(
    {"--continue", "-c", "--resume", "-r", "--fork-session"}
)

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['tracker_sessions_registry', 'tracker_sessions_launch', 'tracker_sessions_restore_opts', 'tracker_sessions_boot', 'tracker_sessions_transfer_source', 'tracker_sessions_registry_ops', 'tracker_sessions_sessions', 'tracker_sessions_titles', 'tracker_sessions_attach', 'tracker_sessions_spawn', 'tracker_sessions_restore', 'tracker_sessions_transfer_ui']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader




if __name__ == "__main__":
    _, pane_id, pane_pid, session_name = sys.argv
    sys.exit(0 if interrupt_allowed(pane_id, int(pane_pid), session_name) else 1)
