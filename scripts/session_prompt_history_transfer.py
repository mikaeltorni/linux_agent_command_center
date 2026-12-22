"""scripts/session_prompt_history.py - transferred-session slice."""
from __future__ import annotations

import re
import sys
from typing import Any

from tracker_sessions import ACC_TRANSFER_SOURCE_TMUX_ENV, get_session_by_tmux_name
from worktree_transfer import (
    TRANSFER_CLOSE_SOURCE_INSTRUCTION,
    TRANSFER_USER_INSTRUCTION_HEADER,
    TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE,
)

_HANDOFF_START = re.compile(
    r"(?:/goal |Goal: )?"
    + ".+?".join(re.escape(part) for part in TRANSFER_WORKTREE_INSTRUCTION_TEMPLATE.split("{path}"))
)
_HANDOFF_EXTRA = re.compile(
    r"\n\n" + re.escape(TRANSFER_USER_INSTRUCTION_HEADER) + r"\n(?P<extra>.*?)"
    r"(?:\n\n(?:Chat transcript file|Compacted chat-history instructions file): [^\n]+?)?"
    r"(?:\n\nOriginal task note: .*?)?"
    r"(?:\n\n" + re.escape(TRANSFER_CLOSE_SOURCE_INSTRUCTION) + r")?"
    r"(?P<images> 🖼 [\d,]+)?\Z",
    re.DOTALL,
)


def transfer_extra_instructions(text: str) -> str | None:
    """Extract the user's own words from a generated transfer prompt.

    Parameters: text - cleaned user prompt.
    Returns: extra instructions, empty when none were given, or None for an ordinary prompt.
    """
    print(f"text=<redacted length={len(text)}>", file=sys.stderr)
    result = None
    if _HANDOFF_START.match(text):
        match = _HANDOFF_EXTRA.search(text)
        result = (match["extra"].strip() + (match["images"] or "")) if match else ""
    print(f"result=<redacted length={len(result) if result is not None else None}>", file=sys.stderr)
    return result


def _transfer_source(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Find the session a receiver was transferred from.

    Parameters: entry - registry row.
    Returns: saved source snapshot, else its live registry row, else None.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    result = entry.get("transfer_source")
    if not isinstance(result, dict):
        env = entry.get("launch_env")
        source_tmux = str(env.get(ACC_TRANSFER_SOURCE_TMUX_ENV) or "") if isinstance(env, dict) else ""
        result = get_session_by_tmux_name(source_tmux) if source_tmux else None
        if result and result.get("id") == entry.get("id"):
            result = None
    print(f"source_id={result.get('id') if result else None}", file=sys.stderr)
    return result


def prompt_records_for_session(entry: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """Return human prompts with attachments, including those inherited by transfer.

    Parameters: entry - registered session identifying the provider and transcript.
    Returns: display text and image sources, source prompts first, without generated handoff text.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    source = _transfer_source(entry)
    records = prompt_records_for_session(source) if source else []
    for prompt, images in _recorded_prompts(entry):
        extra = transfer_extra_instructions(prompt)
        text = prompt if extra is None else extra
        if text:
            records.append((text, images))
    print(f"records=<redacted count={len(records)}>", file=sys.stderr)
    return records


def prompts_for_session(entry: dict[str, Any]) -> list[str]:
    """Return human prompt text oldest first, including text inherited by transfer.

    Parameters: entry - registered session identifying the provider and transcript.
    Returns: source prompts followed by this session's prompts, with image markers shown.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    result = [text for text, _ in prompt_records_for_session(entry)]
    print(f"prompts=<redacted count={len(result)}>", file=sys.stderr)
    return result


def discussion_for_session(entry: dict[str, Any]) -> list[dict[str, str]]:
    """Return the rendered discussion with inherited turns and a transfer row.

    Parameters: entry - registry row.
    Returns: source rows, a separate transfer mention, then this session's own rows.
    """
    print(f"session_id={entry.get('id')}", file=sys.stderr)
    source = _transfer_source(entry)
    transferred = source is not None
    own = []
    for row in _recorded_discussion(entry):
        extra = transfer_extra_instructions(row["text"]) if row["role"] == "user" else None
        if extra is None:
            own.append(row)
            continue
        transferred = True
        if extra:
            own.append(row | {"text": extra})
    result = discussion_for_session(source) if source else []
    if transferred:
        kind = str(source.get("kind") or "").capitalize() if source else ""
        stamp = _timestamp_text(entry.get("created_at"))
        result.append({"role": "work",
                       "text": f"Transferred from {kind} session" if kind else "Session transferred",
                       **({"at": stamp} if stamp else {})})
    result.extend(own)
    print(f"result=<redacted count={len(result)}>", file=sys.stderr)
    return result
