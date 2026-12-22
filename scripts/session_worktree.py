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

# A tracker process performs one complete line-by-line scan per native session,
# then only inspects appended transcript tails. The selected linked worktree is
# sticky until another validated tool target appears or that worktree vanishes.
_SCANNED_SESSIONS: set[tuple[str, str, str, str]] = set()
_SCANNED_FILES: dict[tuple[str, str, str, str], set[str]] = {}
_SESSION_WORKTREES: dict[tuple[str, str, str, str], str] = {}
_SESSION_ALL_WORKTREES: dict[tuple[str, str, str, str], set[str]] = {}

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['session_worktree_checkpoints', 'session_worktree_decode', 'session_worktree_linked', 'session_worktree_kinds', 'session_worktree_list', 'session_worktree_latest', 'session_worktree_grok', 'session_worktree_tools', 'session_worktree_vibe', 'session_worktree_antigravity', 'session_worktree_evidence', 'session_worktree_review']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


