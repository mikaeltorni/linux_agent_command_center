"""Locate Antigravity transcripts and read the images attached at launch."""

from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path
from typing import Any

from session_worktree import _antigravity_session_files

_INITIAL_IMAGES = "--acc-initial-images="


def antigravity_home(entry: dict[str, Any]) -> Path:
    """Resolve the Antigravity CLI home for one registry row.

    Parameters: entry - ACC registry row with an optional launch_env mapping.
    Returns: configured or default Antigravity home directory.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    env = entry.get("launch_env") if isinstance(entry.get("launch_env"), dict) else {}
    configured = str(env.get("ANTIGRAVITY_HOME") or os.environ.get("ANTIGRAVITY_HOME") or "")
    result = Path(configured).expanduser() if configured else Path.home() / ".gemini" / "antigravity-cli"
    print(result, file=sys.stderr)
    return result


def antigravity_transcript_files(entry: dict[str, Any]) -> list[Path]:
    """Locate the native transcript for the row's exact Antigravity runtime id.

    Parameters: entry - ACC registry row with runtime_session_id and launch_env.
    Returns: preferred transcript paths, or empty when the id is missing or unsafe.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    runtime_id = str(entry.get("runtime_session_id") or "").strip()
    result = _antigravity_session_files(runtime_id, str(antigravity_home(entry))) if runtime_id else []
    print(result, file=sys.stderr)
    return result


def _initial_image_paths(value: Any) -> list[str]:
    """Decode one ``--acc-initial-images`` launch argument without exposing its paths.

    Parameters: value - JSON or Python list text following the launch flag.
    Returns: non-empty image path strings, or an empty list when malformed.
    """
    print(f"value_type={type(value).__name__}", file=sys.stderr)
    decoded = None
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        try:
            decoded = ast.literal_eval(str(value))
        except (SyntaxError, ValueError):
            decoded = None
    result = [
        item.strip() for item in decoded
        if isinstance(item, str) and item.strip()
    ] if isinstance(decoded, list) else []
    print(f"result_count={len(result)}", file=sys.stderr)
    return result


def antigravity_launch_images(entry: dict[str, Any]) -> list[str]:
    """Read image paths attached by the ACC Antigravity launch command.

    Parameters: entry - ACC registry row with a launch_command list.
    Returns: launch attachment paths, or empty when none were supplied.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    command = entry.get("launch_command")
    result: list[str] = []
    if isinstance(command, list):
        for index, token in enumerate(command):
            if not isinstance(token, str):
                continue
            if token == "--acc-initial-images" and index + 1 < len(command):
                result = _initial_image_paths(command[index + 1])
            elif token.startswith(_INITIAL_IMAGES):
                result = _initial_image_paths(token[len(_INITIAL_IMAGES):])
            if result:
                break
    print(f"result_count={len(result)}", file=sys.stderr)
    return result
