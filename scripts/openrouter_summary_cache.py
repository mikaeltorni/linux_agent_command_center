#!/usr/bin/env python3
"""OpenRouter summary label cache helpers.

Components:
  - summary_cache_ttl(): Resolve cache lifetime from environment.
  - summary_cache_dir(): Resolve the shared on-disk cache directory.
  - read_cached_label(model, prompt): Read a fresh cached label if available.
  - write_cached_label(model, prompt, label): Best-effort cache write.

The cache is shared by separate tracker processes so a prompt summarized at
turn start for a terminal title can be reused at turn end for the spoken
announcement.
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

# How long a cached label stays valid. The title is summarized at turn start
# and the announcement at turn end, so the window only needs to outlast a
# single agent turn; six hours covers even very long-running turns while
# bounding how stale a reused label for an identical prompt can get. Override
# with OPENROUTER_SUMMARY_CACHE_TTL (seconds); a value <= 0 disables the cache.
DEFAULT_SUMMARY_CACHE_TTL_SECONDS = 6 * 60 * 60


def summary_cache_ttl() -> float:
    """Return the cache lifetime in seconds (``<= 0`` disables caching)."""
    raw = (os.environ.get("OPENROUTER_SUMMARY_CACHE_TTL") or "").strip()
    if not raw:
        return float(DEFAULT_SUMMARY_CACHE_TTL_SECONDS)
    try:
        return float(raw)
    except ValueError:
        return float(DEFAULT_SUMMARY_CACHE_TTL_SECONDS)


def summary_cache_dir() -> Path:
    """Return the directory holding cached summary labels.

    Defaults under the tracker state dir so it sits beside the voice cache and
    is cleaned up by the same state lifecycle. ``OPENROUTER_SUMMARY_CACHE_DIR``
    overrides it for tests and explicit deployments.
    """
    override = (os.environ.get("OPENROUTER_SUMMARY_CACHE_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    state_home = (os.environ.get("XDG_STATE_HOME") or "").strip() or str(
        Path.home() / ".local" / "state"
    )
    return Path(state_home) / "codex-agent-tracker" / "summary-cache"


def _summary_cache_path(model: str, prompt: str) -> Path:
    """Return the cache file path for a ``(model, prompt)`` pair."""
    digest = hashlib.sha256(f"{model}\n{prompt}".encode("utf-8")).hexdigest()
    return summary_cache_dir() / f"{digest}.txt"


def read_cached_label(model: str, prompt: str) -> str | None:
    """Return a fresh cached label for ``prompt``, or ``None`` to summarize.

    Never raises: any filesystem problem is treated as a cache miss so the
    caller falls back to a live summarization.
    """
    ttl = summary_cache_ttl()
    if ttl <= 0:
        return None
    try:
        path = _summary_cache_path(model, prompt)
        if not path.is_file():
            return None
        if (time.time() - path.stat().st_mtime) > ttl:
            return None
        label = path.read_text(encoding="utf-8").strip()
        return label or None
    except OSError:
        return None


def write_cached_label(model: str, prompt: str, label: str) -> None:
    """Persist ``label`` for ``prompt`` so the paired call site reuses it.

    Never raises: caching is best-effort and a write failure must not break the
    announcement it supports.
    """
    if not label or summary_cache_ttl() <= 0:
        return
    try:
        path = _summary_cache_path(model, prompt)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(label, encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass
