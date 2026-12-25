"""scripts/session_prompt_history.py — history_text slice.
"""
from __future__ import annotations


import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Iterable
import acc_native
from session_worktree import (
    _claude_session_files,
    _grok_session_files,
    _session_files,
    _vibe_session_files,
)




def _claude_user_text(record: dict[str, Any]) -> str:
    """Extract one real Claude user turn, leaving assistant and tool records out.

    Parameters: record - native transcript item.
    Returns: user text or an empty string for other records.
    """
    print("record=<private transcript item>", file=sys.stderr)
    result = acc_native.call(logger, "claude_prompt", record=record)
    print(f"result_length={len(result)}", file=sys.stderr)
    return result


def _transcript_files(entry: dict[str, Any]) -> list[Path]:
    """Locate only transcript files tied to the row's recorded runtime id.

    Parameters: entry - ACC registry row with kind, runtime id and launch env.
    Returns: provider transcript paths for that exact runtime id, possibly empty.
    """
    print(f"session_id={entry.get('id')} kind={entry.get('kind')} runtime_id={entry.get('runtime_session_id')}", file=sys.stderr)
    kind = str(entry.get("kind") or "")
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    result: list[Path] = []
    if not runtime_id or not all(char.isalnum() or char in "-_" for char in runtime_id):
        print(result, file=sys.stderr)
        return result
    env = entry.get("launch_env") or {}
    if not isinstance(env, dict):
        env = {}
    if kind in CODEX_TRANSCRIPT_KINDS:
        home = str(env.get("CODEX_HOME") or Path.home() / ".codex")
        files = [
            path
            for path in _session_files(runtime_id, home)
            if path.stem.endswith(f"-{runtime_id}")
        ]
        result = list(reversed(files))
    elif kind == "claude":
        result = _claude_session_files(
            runtime_id,
            str(
                env.get("CLAUDE_CONFIG_DIR")
                or os.environ.get("CLAUDE_CONFIG_DIR")
                or ""
            ),
        )
    elif kind == "grok":
        result = _grok_session_files(
            runtime_id,
            str(env.get("GROK_HOME") or env.get("CODEX_HOME") or ""),
        )
    elif kind == "vibe":
        result = _vibe_session_files(
            runtime_id,
            str(env.get("VIBE_HOME") or env.get("CODEX_HOME") or ""),
        )
    elif kind == "cline":
        home = Path(str(env.get("CLINE_HOME") or Path.home() / ".cline")).expanduser()
        path = home / "data" / "sessions" / runtime_id / f"{runtime_id}.messages.json"
        result = [path] if path.is_file() else []
    elif kind == "antigravity":
        result = antigravity_transcript_files(entry)
    print(result, file=sys.stderr)
    return result


def _harness_turns(kind: str, entry: dict[str, Any], *, include_agent: bool) -> list[dict[str, Any]]:
    """Read the turns of a session that has one kind of transcript.

    Parameters: kind - native harness; entry - exact registered session; include_agent - keep replies.
    Returns: turns with raw text, times, phases and an ``_images`` list for user turns.
    """
    print(f"kind={kind} entry={object.__repr__(entry)} include_agent={include_agent}", file=sys.stderr)
    files = _transcript_files(entry) if kind in {"antigravity", "claude", "cline", "grok", "vibe"} else []
    result = acc_native.call(
        logger, "harness_turns", kind=kind, files=[str(path) for path in files],
        launch=str(entry.get("copy_prompt") or ""), agent=include_agent,
    ) if files else []
    print(f"turns={len(result)}", file=sys.stderr)
    return result


def _records(files: Iterable[Path]) -> Iterable[dict[str, Any]]:
    """Stream complete JSONL files without retaining assistant text in memory."""
    for path in files:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict):
                        yield record
        except OSError as exc:
            logger.warning("prompt history transcript read failed path=%s error=%s", path, exc)
