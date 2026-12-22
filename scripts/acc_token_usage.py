#!/usr/bin/env python3
"""Count reported CLI tokens and estimate per-harness tokens-per-second.

Agent Command Center aggregates usage across providers and delegates Codex
rollout parsing to linux_codex_token_counter_dep. It reads local Claude,
OpenCode, and Gemini history shapes Phrase Automation used to scan, plus Grok
CLI ``inference_done`` records and the per-call usage stored in Antigravity's
``~/.gemini/antigravity-cli/conversations/*.db`` stores, but it
does not import or call that project. Counters are reported values only —
records without a usage field are skipped, never estimated from prompt text.
Vibe usage is split across two sources so the same ``vibe`` harness appears in
both views without double counting: live per-turn rates come from the local
session journals (``~/.vibe/logs/session/**/journal/*.jsonl``, cumulative
``session.tokenUsage`` counters converted to timestamped deltas), while the
Mistral admin usage console (``admin.mistral.ai`` … ``view=costs``) scraped
periodically by ``vibe_admin_usage`` feeds only the retained
daily/total graph from its cached state.

Codex-family homes map to harness ids (``.codex`` / ``.codex-account-N`` →
``codex``, ``.codex-qwen`` → ``qwen``, and so on) so numbered instances never
become their own rate rows.

Components:
  - ``scan_token_increments``: walk CLI histories into timestamped deltas
  - ``collect_usage``: retain missing sources and publish daily/project totals
  - ``tokens_in_window``: sum increments whose timestamps fall in a window
  - ``harness_rates``: per-harness tok/s rows for the model-status payload
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from acc_logging_utils import get_logger, log_call

import vibe_admin_usage

logger = get_logger(__name__)

# Display order matches acc_model_status_bar.PROVIDERS. Gemini is scanned for
# daily totals but is not an ACC harness rate row.
DEFAULT_RATE_HARNESSES: tuple[tuple[str, str], ...] = (
    ("claude", "Claude"),
    ("codex", "Codex"),
    ("grok", "Grok"),
    ("qwen", "Qwen"),
    ("openrouter", "OpenRouter"),
    ("nvidia", "NVIDIA"),
    ("opencode", "OpenCode"),
    ("antigravity", "Antigravity"),
    ("cline", "Cline"),
    ("api", "API"),
    ("vibe", "Vibe"),
)

_FILE_CACHE: dict[str, tuple[tuple[float, ...], tuple[Any, ...]]] = {}

DAILY_PAYLOAD_FILENAME = "daily_token_usage.json"
SOURCE_STATE_FILENAME = "token_usage_sources.json"
SOURCE_IDS_FILENAME = "token_usage_source_ids.json"


@dataclass(frozen=True)
class TokenIncrement:
    """One reported token delta at a known timestamp.

    Attributes:
        timestamp: Unix epoch seconds of the usage record.
        tokens: Positive reported delta (Codex cumulative counters already
            converted to a delta).
        harness: ACC provider kind (``codex``, ``claude``, ``qwen``, …).
        project: Normalized session cwd, or empty when the record has none.
        source: Absolute history file that produced this increment.
        processed_tokens: Input/context/output usage for daily graphs. When
            absent, the provider's existing reported total is used.
    """

    timestamp: float
    tokens: int
    harness: str
    project: str
    source: str
    processed_tokens: int | None = None


@dataclass
class UsageSnapshot:
    """Live increments plus retained daily totals for Phrase Automation.

    Attributes:
        increments: Timestamped deltas from files that still exist.
        daily: Workspace totals keyed by local calendar day.
        by_project: Daily totals keyed by normalized project path.
    """

    increments: list[TokenIncrement] = field(default_factory=list)
    daily: dict[str, int] = field(default_factory=dict)
    by_project: dict[str, dict[str, int]] = field(default_factory=dict)

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['acc_token_usage_paths', 'acc_token_usage_parse', 'acc_token_usage_increments', 'acc_token_usage_more_increments', 'acc_token_usage_vibe', 'acc_token_usage_projects', 'acc_token_usage_io', 'acc_token_usage_merge2', 'acc_token_usage_proxy', 'acc_token_usage_collect', 'acc_token_usage_rates']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


