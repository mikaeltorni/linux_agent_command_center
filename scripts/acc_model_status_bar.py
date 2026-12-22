#!/usr/bin/env python3
"""Provider-grouped payload for the ACC model status bar dock indicator.

The tracker monitor already publishes per-agent lifecycle rows to
``agent_status_snapshot.json``. That document is keyed by tmux/note id and is
tuned for outline painting, so a desktop indicator would have to re-join it
against the session registry on every redraw. This module owns that join once
and publishes a small, provider-grouped document
(``model_status_bar.json``) that a GNOME Shell extension can read directly:

* one row per provider (Codex, Claude, Grok, Qwen, …) with the number of live
  and currently running agents plus the symbolic icon name to render,
* ``harness_rates``: per-harness estimated tokens-per-second from local CLI
  usage records (independent of Phrase Automation; numbered instances share a
  harness), and
* one nested row per agent with its phase, live-run start (``run_started_at`` /
  ``run_active`` — the same instant the top-right ActivityAgeBanner uses),
  work-history time (``last_worked_at``) and confirmed completion identity
  (``ready_completed_at`` — empty until a turn really finishes),
  summarized title, Phrase Automation project tag, worktree path, git branch,
  model name, and tmux session name for the click-through menu. The visible
  ``RUNNING`` word is replaced by that compact clock when a timer exists.

Consumers:
    agent-command-center model-status [--json|--plain]
    ~/.local/share/gnome-shell/extensions/acc-model-status@local

The payload is written from the same monitor tick that writes the status
snapshot, so it costs one extra JSON write per tick and no extra subprocesses.
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger, log_call
from acc_token_usage import (
    active_harness_rates,
    build_published_harness_rates,
    format_compact_tokens,
)
from agent_model_catalog import display_model
from agent_activity_age import TASK_COLORS, format_run_timer, task_estimate_label
from agent_run_start import parse_iso_instant
from agent_workflow_status import (AWAITING_WORKFLOW_LABEL, INVESTIGATE_PHASE, WorkflowProgress,
                                   read_workflow_progress, read_workflow_request_time, workflow_interaction)
from agent_task_estimation import workflow_source
from rate_limit_timer import window_phase
from session_skills import session_skill_reads
from codex_account_instances import REGISTRY_NAME
from session_worktree import latest_worktree_for_kind, linked_worktrees_for_kind, linked_worktree_root
from tracker_project_context import window_title_description

logger = get_logger(__name__)

PAYLOAD_FILENAME = "model_status_bar.json"

# Agent kinds whose native transcripts expose a linked worktree through
# structured tool inputs. Shared by the display-worktree fallback and the
# per-session ``worktrees`` list so both always agree on the supported set.
WORKTREE_TRANSCRIPT_KINDS = frozenset(
    {"antigravity", "codex", "qwen", "openrouter", "nvidia", "api", "claude", "grok", "vibe"}
)

# Phases published by agent_status_publisher. RUNNING means the agent is
# actively working on a turn; the others are live-but-idle states that still
# belong in the menu (the user wants to see what each terminal is doing).
RUNNING_PHASES = frozenset({"RUNNING"})
ATTENTION_PHASES = frozenset({"WAITING", "INTERRUPTED"})

# Provider metadata, ordered as the indicator renders it. ``icon`` is the
# symbolic icon base name shipped with the extension; ``label`` is the
# human-facing provider name used in the menu header and tooltips.
PROVIDERS: tuple[dict[str, str], ...] = (
    {"kind": "claude", "label": "Claude", "icon": "acc-provider-claude-symbolic"},
    {"kind": "codex", "label": "Codex", "icon": "acc-provider-codex-symbolic"},
    {"kind": "grok", "label": "Grok", "icon": "acc-provider-grok-symbolic"},
    {"kind": "qwen", "label": "Qwen", "icon": "acc-provider-qwen-symbolic"},
    {"kind": "openrouter", "label": "OpenRouter", "icon": "acc-provider-openrouter-symbolic"},
    {"kind": "nvidia", "label": "NVIDIA", "icon": "acc-provider-nvidia-symbolic"},
    {"kind": "opencode", "label": "OpenCode", "icon": "acc-provider-opencode-symbolic"},
    {"kind": "antigravity", "label": "Antigravity", "icon": "acc-provider-antigravity-symbolic"},
    {"kind": "cline", "label": "Cline", "icon": "acc-provider-cline-symbolic"},
    {"kind": "api", "label": "API", "icon": "acc-provider-api-symbolic"},
)
_PROVIDER_BY_KIND = {entry["kind"]: entry for entry in PROVIDERS}
_PROVIDER_ORDER = {entry["kind"]: index for index, entry in enumerate(PROVIDERS)}
_UNKNOWN_ICON = "acc-provider-generic-symbolic"

MAX_TITLE_CHARS = 140

# phrase_automation launch environment key naming the notes document that owns
# the project catalog (project → GNOME workspace placement).
NOTES_FILE_ENV = "KBW_NOTES_FILE"
# Shared worktree store directory name and the branch-type separator used in
# worktree directory names (``<repo>-wt-<type-feature>``); both are needed to
# map a linked worktree back to the canonical checkout the catalog knows.
WORKTREE_STORE_DIR = ".worktrees"
WORKTREE_NAME_SEPARATOR = "-wt-"

# notes_file path → (mtime, project path → workspace, project path → label).
# Keeps the monitor tick free of repeated JSON reads of a document that changes
# rarely while sharing one parse between workspace and tag lookups.
_PROJECT_CACHE: dict[str, tuple[object, dict[str, int], dict[str, str]]] = {}

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['acc_model_status_bar_meta', 'acc_model_status_bar_workflow_payload', 'acc_model_status_bar_context', 'acc_model_status_bar_rows', 'acc_model_status_bar_payload', 'acc_model_status_bar_publish', 'acc_model_status_bar_read']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


