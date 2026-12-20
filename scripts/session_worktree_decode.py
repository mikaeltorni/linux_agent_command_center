"""scripts/session_worktree.py — decode slice.
"""
from __future__ import annotations


import json
from pathlib import Path
from typing import Any, Iterable




def _decode_json_string(value: str) -> str:
    """Decode a JSON-escaped string captured from a rollout payload."""
    try:
        decoded = json.loads(f'"{value}"')
    except (TypeError, ValueError):
        return value
    return decoded if isinstance(decoded, str) else value


def _workdirs_from_value(value: Any) -> Iterable[str]:
    """Yield workdir values from structured or source-code tool payloads."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"workdir", "working_directory"} and isinstance(child, str):
                yield child
            yield from _workdirs_from_value(child)
        return
    if isinstance(value, list):
        for child in value:
            yield from _workdirs_from_value(child)
        return
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        parsed = None
    if parsed is not None and parsed != value:
        yield from _workdirs_from_value(parsed)
    for match in _WORKDIR_JSON_RE.finditer(value):
        yield _decode_json_string(match.group(1))
    for match in _WORKDIR_SOURCE_RE.finditer(value):
        yield match.group(1)


def _codex_tool_inputs(record: dict[str, Any]) -> Iterable[Any]:
    """Yield Codex executed tool inputs, excluding outputs and chat text.

    Live Codex records wrap ``exec_command`` / ``apply_patch`` in a
    ``custom_tool_call`` whose ``input`` is JavaScript source. ``workdir``
    often stays on the launch checkout while the ``cmd`` or patch file path
    names a linked worktree. Command stdout lives on separate
    ``custom_tool_call_output`` records and must not be scanned.

    Args:
        record: One JSONL rollout object (top-level or ``payload``-wrapped).

    Yields:
        Tool-input values (``input``, plus structured ``cmd`` / ``workdir``
        fields when present on the call object itself).
    """
    payload = record.get("payload")
    sources = []
    if isinstance(payload, dict):
        sources.append(payload)
    sources.append(record)
    for source in sources:
        if source.get("type") != "custom_tool_call":
            continue
        if "input" in source:
            yield source["input"]
        for key in ("cmd", "command", "workdir", "working_directory", "cwd"):
            if key in source:
                yield source[key]


def _rollout_workdirs(
    session_files: Iterable[Path], *, tail_only: bool = False
) -> Iterable[str]:
    """Yield Codex tool-input workdirs and absolute paths in transcript order.

    Only ``custom_tool_call`` inputs count: exec ``cmd`` text, apply-patch
    file paths, and explicit ``workdir`` / ``working_directory`` fields.
    Tool output (``custom_tool_call_output``, command stdout, ``git worktree
    list`` dumps) is ignored so listed trees cannot steal the title.

    Args:
        session_files: Rollout JSONL paths, newest first.
        tail_only: Read only each file's bounded tail after the cold full scan.
    """
    for path in reversed(list(session_files)):
        try:
            lines: Iterable[str]
            if tail_only:
                lines = _tail_lines(path)
            else:
                lines = path.open(encoding="utf-8")
            try:
                for line in lines:
                    try:
                        record = json.loads(line)
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(record, dict):
                        continue
                    for value in _codex_tool_inputs(record):
                        yield from _workdirs_from_value(value)
                        yield from _absolute_paths_from_value(value)
            finally:
                close = getattr(lines, "close", None)
                if close is not None:
                    close()
        except OSError as exc:
            logger.warning("session rollout read failed path=%s: %s", path, exc)


def _path_is_dir(path: Path) -> bool:
    """Return whether ``path`` is a directory, treating permission errors as no."""
    try:
        return path.is_dir()
    except OSError as exc:
        logger.debug("directory probe failed path=%s: %s", path, exc)
        return False


def _git_marker_kind(marker: Path) -> str:
    """Return ``dir``, ``file``, or ``""`` for a ``.git`` marker.

    Unreadable markers (``/var/lib/docker/.git``) must not abort a scan.
    """
    try:
        if marker.is_dir():
            return "dir"
        if marker.is_file():
            return "file"
    except OSError as exc:
        logger.debug("git marker unreadable path=%s: %s", marker, exc)
    return ""
