#!/usr/bin/env python3
"""Resolve linked Git worktrees from recorded agent tool activity.

Codex, Claude, Grok, Vibe, and Antigravity expose different transcript shapes
while their native TUIs often keep the launch directory in status fields. This
module scans each provider's structured tool records, validates standard
linked-worktree roots across routed owner repositories, and retains the latest
selection plus the set of live worktrees used by each session for status
surfaces.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call
from agent_workflow_status import assigned_workflow_path

logger = get_logger(__name__)

_WORKDIR_JSON_RE = re.compile(r'"workdir"\s*:\s*"((?:\\.|[^"\\])*)"')
_WORKDIR_SOURCE_RE = re.compile(r"\bworkdir\s*:\s*['\"]([^'\"]+)['\"]")
_ABS_PATH_RE = re.compile(r"/[\w.][\w.@%+/-]*")

# Tail window per transcript file after the cold full scan. Active worktree
# targets repeat across tool records, so bounded refreshes stay cheap even for
# multi-megabyte transcripts.
_TAIL_BYTES = 262_144

# Codex homes hold thousands of rollouts, so found paths are reused briefly.
# Misses are never kept: a new session's rollout must be seen on the next pass.
_ROLLOUT_PATHS_TTL_SECONDS = 30.0
_ROLLOUT_PATHS: dict[tuple[str, str], tuple[float, list[Path]]] = {}

# A tracker process performs one complete line-by-line scan per native session,
# then only inspects appended transcript tails. The selected linked worktree is
# sticky until another validated tool target appears or that worktree vanishes.
_SCANNED_SESSIONS: set[tuple[str, str, str, str]] = set()
_SCANNED_FILES: dict[tuple[str, str, str, str], set[str]] = {}
# Tail evidence per transcript, reused while its (mtime_ns, size) is unchanged.
_TAIL_EVIDENCE: dict[
    tuple[str, str, str, str],
    dict[str, tuple[tuple[int, int], dict[str, int], dict[str, int]]],
] = {}
_SESSION_WORKTREES: dict[tuple[str, str, str, str], str] = {}
_SESSION_ALL_WORKTREES: dict[tuple[str, str, str, str], set[str]] = {}

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['session_worktree_checkpoints', 'session_worktree_decode', 'session_worktree_linked', 'session_worktree_kinds', 'session_worktree_list', 'session_worktree_latest', 'session_worktree_grok', 'session_worktree_tools', 'session_worktree_vibe', 'session_worktree_antigravity', 'session_worktree_evidence', 'session_worktree_review'])


