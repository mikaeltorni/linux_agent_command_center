"""scripts/session_prompt_history.py — vibe_meta slice.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Iterable




def _vibe_journal_model(roots: list[Path]) -> str:
    """Scan session journals newest-first for the resolved completion model.

    Parameters: roots - candidate session transcript roots from _vibe_transcript_roots.
    Returns: the last agent_config completion model in the newest segment that has one, or "".
    """
    result = _vibe_journal_completion(roots, "model")
    print(result)
    return result


def _vibe_journal_effort(roots: list[Path]) -> str:
    """Scan session journals newest-first for the resolved completion reasoning effort.

    Parameters: roots - candidate session transcript roots from _vibe_transcript_roots.
    Returns: the last agent_config completion reasoning_effort in the newest segment that has one, or "".
    """
    result = _vibe_journal_completion(roots, "reasoning_effort")
    print(result)
    return result


def vibe_session_model(entry: dict[str, Any]) -> str:
    """Resolve the model one Vibe session actually runs, for status and taskbar display.

    Parameters: entry - ACC registry row for one vibe session.
    Returns: raw model id/alias from launch env, observed model, transcript, or Vibe config; "" when unknown.
    """
    print(f"entry={object.__repr__(entry)}")
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    for key in ("VIBE_ACTIVE_MODEL", "CODEX_AGENT_MODEL_NAME"):
        selected = str(env.get(key) or "").strip()
        if selected:
            print(selected)
            return selected
    observed = str(entry.get("observed_model") or "").strip()
    if observed:
        print(observed)
        return observed
    roots = _vibe_transcript_roots(entry, env)
    result = ""
    for root in roots:
        meta = root / "meta.json"
        try:
            stamp = meta.stat()
            result = _vibe_meta_model(meta, stamp.st_mtime_ns, stamp.st_size)
        except OSError:
            result = ""
        if result:
            break
    if not result:
        result = _vibe_journal_model(roots)
    if not result:
        home = str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or os.environ.get("VIBE_HOME") or Path.home() / ".vibe")
        config = Path(home).expanduser() / "config.toml"
        try:
            stamp = config.stat()
            result = _vibe_config_model(config, stamp.st_mtime_ns, stamp.st_size)
        except OSError:
            result = ""
    print(result)
    return result


def vibe_session_effort(entry: dict[str, Any]) -> str:
    """Resolve the thinking level one Vibe session actually runs, for status and taskbar display.

    Parameters: entry - ACC registry row for one vibe session.
    Returns: lowercase effort from launch env, observed value, transcript meta or journal,
        or the Vibe config; "" when unknown.
    """
    print(f"entry={object.__repr__(entry)}")
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    for key in ("CODEX_AGENT_REASONING_EFFORT", "VIBE_REASONING_EFFORT", "VIBE_THINKING"):
        selected = str(env.get(key) or "").strip()
        if selected:
            result = selected.lower()
            print(result)
            return result
    thinking_keys = sorted(key for key in env if key.startswith("VIBE_MODELS__") and key.endswith("__THINKING"))
    for key in thinking_keys:
        selected = str(env.get(key) or "").strip()
        if selected:
            result = selected.lower()
            print(result)
            return result
    observed = str(entry.get("observed_reasoning_effort") or "").strip()
    if observed:
        result = observed.lower()
        print(result)
        return result
    roots = _vibe_transcript_roots(entry, env)
    result = ""
    for root in roots:
        meta = root / "meta.json"
        try:
            stamp = meta.stat()
            result = _vibe_meta_effort(meta, stamp.st_mtime_ns, stamp.st_size)
        except OSError:
            result = ""
        if result:
            break
    if not result:
        result = _vibe_journal_effort(roots)
    if not result:
        home = str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or os.environ.get("VIBE_HOME") or Path.home() / ".vibe")
        config = Path(home).expanduser() / "config.toml"
        try:
            stamp = config.stat()
            result = _vibe_config_thinking(config, stamp.st_mtime_ns, stamp.st_size, vibe_session_model(entry))
        except OSError:
            result = ""
    result = result.strip().lower()
    print(result)
    return result
