"""Read measured phases and per-feature cycles from one launch-project plan.

Wrapped sessions store plans in tracker state. A new user turn archives its
previous plan. Readers also support older project-local plans.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from html import escape
from pathlib import Path

WorkflowTask = tuple[str, str]
PLAN_SIZE_LIMIT = 64_000
WORKFLOW_CHECKPOINT_INTERVAL_NS = 15 * 60 * 10**9
INVESTIGATE_PHASE = 'Investigate'
AWAITING_WORKFLOW_LABEL = f'{INVESTIGATE_PHASE} · Awaiting plan'
LEGACY_PHASE_NAMES = ('Establish worktree', 'Plan', 'Write code', 'Write documentation')
PHASE_NAMES = (INVESTIGATE_PHASE, 'Plan', 'Establish worktree', 'Write code', 'Write documentation')
STAGE_LABELS = {'3.1': 'Write tests', '3.2': 'Write code', '3.3': 'Commit'}
SKIPPED_STEP_PREVIEW_LIMIT = 3
STATUSES = frozenset({'pending', 'in_progress', 'complete', 'skipped'})
JOURNAL_STOP_MESSAGE_ID = 'd93fb3c9c24d451a97cea615ce59c00b'

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['agent_workflow_status_model', 'agent_workflow_status_files', 'agent_workflow_status_agents', 'agent_workflow_status_request', 'agent_workflow_status_completion', 'agent_workflow_status_shutdown', 'agent_workflow_status_lifecycle', 'agent_workflow_status_native', 'agent_workflow_status_starts', 'agent_workflow_status_progress', 'agent_workflow_status_checkpoint', 'agent_workflow_status_tasks']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


