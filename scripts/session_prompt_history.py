"""Read one ACC conversation and show prompts with their per-turn model settings.

Only the registry row's exact runtime id is used. The launch prompt is retained
when a provider has not written its transcript yet; unrelated recent sessions
are never used as a fallback. Codex-family ``turn_context`` records preserve
model and effort changes made during a session.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python < 3.11
    tomllib = None
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger
from agent_model_catalog import strip_free_marker
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_json_records,
    _vibe_session_files,
)
from session_prompt_images import (
    IMAGE_CONTEXT_HEADER,
    append_native_image_marker,
    appendix_image_marker,
    compact_context_images,
    compact_context_preview,
    history_prompt_identity,
    split_image_appendix,
)
from session_prompt_antigravity import (
    antigravity_launch_images,
    antigravity_prompts,
    antigravity_transcript_files,
    antigravity_turns,
)
from session_prompt_image_files import launch_image_sources, prompt_image_sources
from session_prompt_media import (
    codex_content_image_sources,
    codex_event_image_sources,
    content_image_sources,
    grok_content,
    grok_stream_content,
)
from session_prompt_opencode import (
    opencode_conversation as _opencode_conversation,
    opencode_prompts as _opencode_prompts,
)
from session_prompt_text import text_content as _text_content
from tracker_sessions import (
    BOOT_CONTINUATION_PROMPT,
    assigned_runtime_session_id,
    ensure_gui_session_env,
)

logger = get_logger(__name__)
CODEX_TRANSCRIPT_KINDS = frozenset({"codex", "qwen", "openrouter", "nvidia", "api"})

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
import os as _s_os
from importlib.machinery import SourceFileLoader as _s_loader  # Reuses saved bytecode.
_s_here = _s_os.path.dirname(_s_os.path.realpath(__file__))
for _s_part in ['session_prompt_history_text', 'session_prompt_history_codex_prompt', 'session_prompt_history_markers', 'session_prompt_history_history_text', 'session_prompt_history_vibe_prompts', 'session_prompt_history_prompts', 'session_prompt_history_vibe_roots', 'session_prompt_history_vibe_meta', 'session_prompt_history_vibe_goal', 'session_prompt_history_conversations', 'session_prompt_history_transfer', 'session_prompt_history_popup', 'session_prompt_history_popup_images', 'session_prompt_history_popup_run', 'session_prompt_history_popup_show']:
    _s_path = _s_os.path.join(_s_here, _s_part + '.py')
    exec(_s_loader(_s_part, _s_path).get_code(_s_part), globals())
del _s_os, _s_here, _s_part, _s_path, _s_loader


