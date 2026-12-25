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
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from acc_logging_utils import get_logger, log_call
from agent_workflow_status import assigned_workflow_path

logger = get_logger(__name__)

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['session_worktree_lookup', 'session_worktree_checkpoints', 'session_worktree_linked', 'session_worktree_list', 'session_worktree_grok', 'session_worktree_vibe', 'session_worktree_review'])


