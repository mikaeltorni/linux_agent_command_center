"""scripts/session_worktree.py — antigravity slice.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Iterable




def _record_linked_roots(values: Iterable[Any], resolved: dict[str, str] | None = None) -> set[str]:
    """Return linked worktree roots referenced by one tool-action record.

    Parameters: values - tool inputs from one record; resolved - lookups shared within one scan.
    Returns: distinct linked worktree roots.
    """
    print(f"values={len(values) if isinstance(values, list) else type(values).__name__} "
          f"resolved={None if resolved is None else len(resolved)}", file=sys.stderr)
    resolved = {} if resolved is None else resolved
    roots: set[str] = set()
    for value in values:
        for raw_path in _absolute_paths_from_value(value):
            key = str(raw_path)
            if key not in resolved:
                resolved[key] = linked_worktree_root(raw_path)
            if resolved[key]:
                roots.add(resolved[key])
    print(roots, file=sys.stderr)
    return roots


def _valid_antigravity_session_id(session_id: str) -> str:
    """Validate an Antigravity conversation id as a single safe path segment.

    Parameters: session_id - candidate Antigravity conversation identifier.
    Returns: stripped single-segment identifier, or empty string when invalid.
    """
    print(f"session_id={session_id}", file=sys.stderr)
    cleaned = (session_id or "").strip()
    if (
        not cleaned
        or cleaned in {".", ".."}
        or "/" in cleaned
        or "\\" in cleaned
        or Path(cleaned).name != cleaned
    ):
        result = ""
    else:
        result = cleaned
    print(result, file=sys.stderr)
    return result


def _antigravity_session_files(session_id: str, antigravity_home: str = "") -> list[Path]:
    """Return the Antigravity transcript log file for ``session_id``.

    Antigravity stores each session under
    ``~/.gemini/antigravity-cli/brain/<session-id>/.system_generated/logs/``.
    ``transcript_full.jsonl`` is preferred because ``transcript.jsonl`` can
    truncate large ``tool_calls`` payloads; ``transcript.jsonl`` is used only
    when the full file is absent.

    Parameters: session_id - Antigravity runtime conversation id;
        antigravity_home - optional Antigravity CLI home override.
    Returns: list containing the preferred transcript path, or empty list.
    """
    print(
        f"session_id={session_id} antigravity_home={antigravity_home}",
        file=sys.stderr,
    )
    safe_id = _valid_antigravity_session_id(session_id)
    if not safe_id:
        result: list[Path] = []
        print(result, file=sys.stderr)
        return result
    home = Path(antigravity_home or _provider_home_for_kind("antigravity")).expanduser()
    logs_dir = home / "brain" / safe_id / ".system_generated" / "logs"
    result = []
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        candidate = logs_dir / name
        try:
            if candidate.is_file():
                result = [candidate]
                break
        except OSError as exc:
            logger.warning("antigravity transcript probe failed path=%s: %s", candidate, exc)
    print(result, file=sys.stderr)
    return result


def _antigravity_tool_inputs(record: dict[str, Any]) -> list[str]:
    """Extract absolute paths from executed Antigravity tool-call arguments.

    Only ``PLANNER_RESPONSE`` records carry model-emitted ``tool_calls``.
    User prompts (``USER_INPUT``), system messages (``SYSTEM_MESSAGE``), tool
    outputs (``GENERIC``), ``thinking``, and plain assistant ``content`` are
    excluded so command output or chat text cannot claim an unrelated worktree.

    Parameters: record - decoded JSON object from an Antigravity transcript.
    Returns: deduplicated absolute paths referenced in executed tool-call args.
    """
    print(f"record={object.__repr__(record)}", file=sys.stderr)
    seen: dict[str, None] = {}
    if isinstance(record, dict) and record.get("type") == "PLANNER_RESPONSE":
        tool_calls = record.get("tool_calls")
        if isinstance(tool_calls, list):
            for call in tool_calls:
                if isinstance(call, dict) and "args" in call:
                    for path in _absolute_paths_from_value(call.get("args")):
                        seen.setdefault(path, None)
    result = list(seen)
    print(result, file=sys.stderr)
    return result
