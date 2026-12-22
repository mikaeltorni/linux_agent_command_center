"""Read user requests, uploaded-image counts and replies from Antigravity transcripts."""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from acc_logging_utils import get_logger
from session_prompt_text import text_content as _text_content
from session_worktree import _antigravity_session_files

logger = get_logger(__name__)
_USER_REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_UPLOAD_COUNT = re.compile(r"The user has uploaded\s+(\d+)\s+image\(s\):", re.IGNORECASE)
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


def _records(files: list[Path]) -> list[dict[str, Any]]:
    """Read complete JSONL records from the located Antigravity transcripts.

    Parameters: files - transcript paths returned for the exact runtime id.
    Returns: decoded record mappings in file order.
    """
    print(f"files={files}", file=sys.stderr)
    result: list[dict[str, Any]] = []
    for path in files:
        try:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(record, dict):
                        result.append(record)
        except OSError as exc:
            logger.warning("antigravity prompt transcript read failed path=%s error=%s", path, exc)
    print(f"records={len(result)}", file=sys.stderr)
    return result


def _user_turn(record: dict[str, Any]) -> dict[str, Any] | None:
    """Extract one explicit Antigravity user request and its native image count.

    Parameters: record - decoded transcript record.
    Returns: user turn with internal ``_images`` sources, or None for other records.
    """
    print(f"record_type={record.get('type')}", file=sys.stderr)
    result = None
    if record.get("type") == "USER_INPUT" and record.get("source") == "USER_EXPLICIT":
        content = str(record.get("content") or "")
        match = _USER_REQUEST.search(content)
        text = match.group(1).strip() if match else ""
        media = record.get("media")
        images = [
            str(item.get("uri") or "") for item in media
            if isinstance(item, dict) and str(item.get("mime_type") or "").startswith("image/")
        ] if isinstance(media, list) else []
        upload_match = _UPLOAD_COUNT.search(content)
        upload_images = int(upload_match.group(1)) if upload_match else 0
        images += [""] * (upload_images - len(images))
        if text or images:
            result = {"role": "user", "text": text, "_images": images}
    print(f"turn={'yes' if result else 'no'}", file=sys.stderr)
    return result


def _assistant_turn(record: dict[str, Any]) -> dict[str, Any] | None:
    """Extract one visible Antigravity planner reply.

    Parameters: record - decoded transcript record.
    Returns: assistant turn, or None when the planner response has no visible text.
    """
    print(f"record_type={record.get('type')}", file=sys.stderr)
    result = None
    if record.get("type") == "PLANNER_RESPONSE":
        text = _text_content(record.get("content"))
        if text:
            result = {"role": "agent", "text": text}
    print(f"turn={'yes' if result else 'no'}", file=sys.stderr)
    return result


def antigravity_turns(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Read ordered Antigravity user and assistant turns for one registry row.

    Parameters: entry - ACC registry row for the exact Antigravity conversation.
    Returns: ordered turns; user turns retain internal native image sources.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    turns = []
    for record in _records(antigravity_transcript_files(entry)):
        turn = _user_turn(record) or _assistant_turn(record)
        if turn is not None:
            turns.append(turn)
    print(f"turns={len(turns)}", file=sys.stderr)
    return turns


def antigravity_prompts(entry: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """Read Antigravity user prompts with their native images.

    Parameters: entry - ACC registry row for the exact Antigravity conversation.
    Returns: ordered user prompt text and image-source pairs.
    """
    print(f"entry={object.__repr__(entry)}", file=sys.stderr)
    result = [
        (str(turn.get("text") or ""), turn.get("_images") or [])
        for turn in antigravity_turns(entry)
        if turn.get("role") == "user"
    ]
    print(f"prompts={len(result)}", file=sys.stderr)
    return result
