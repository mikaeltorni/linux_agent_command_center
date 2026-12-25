"""agent_status_publisher.py — pane line parsing, write-change detection and pane activity updates.
"""
from __future__ import annotations
import sys


import hashlib
import json
import re
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from agent_phase_resolve import (
    PHASE_DONE,
    PHASE_DRAFT,
    PHASE_ATTN,
    DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    DEFAULT_INACTIVE_DONE_SECONDS,
    LifecycleDecision,
    PHASE_INTERRUPTED,
    PHASE_RUNNING,
    PHASE_STOPPED,
    POSITIVE_RUN_EVIDENCE_REASONS,
    REASON_RECENT_PANE_ACTIVITY,
    codex_footer_elapsed_seconds,
    codex_footer_reasoning_effort,
    live_text_box_present,
    live_text_box_has_draft,
    pane_has_active_goal,
    pane_completed_footer,
    resolve_last_activity_at,
    resolve_lifecycle_decision,
    require_task_start,
    strip_live_text_box_draft,
)
from stale_pane_monitor import parse_iso_timestamp




# Bare prompt glyphs left after strip_live_text_box_draft (not agent body).
_BARE_PROMPT_LINE_RE = re.compile(r"^[│┃]?\s*[>›❯]\s*$")


@lru_cache(maxsize=8192)
def _is_status_chrome(line: str) -> bool:
    """Tell status chrome from session content; most pane lines repeat between polls.

    Parameters: line - one right-stripped pane line.
    Returns: True when the line shows status instead of session content.
    """
    print("line=<redacted>", file=sys.stderr)
    result = _STATUS_LINE_RE.search(line) is not None
    print(result, file=sys.stderr)
    return result


def _meaningful_pane_lines(text: str) -> list[str]:
    """Return non-empty pane lines with status-chrome noise removed.

    Args:
        text: Pane text after any draft normalization.

    Returns:
        Meaningful content lines in top-to-bottom order.
    """
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if _is_status_chrome(line):
            continue
        lines.append(line)
    return lines


def activity_content_lines(pane_text: str) -> list[str]:
    """Return draft-stripped meaningful lines used for pane activity tracking.

    Args:
        pane_text: Raw tmux pane capture.

    Returns:
        Ordered meaningful lines (prompt glyph kept; draft body removed).
    """
    without_draft = strip_live_text_box_draft(pane_text or "")
    return _meaningful_pane_lines(without_draft)


def _body_lines_without_bare_prompt(lines: list[str]) -> list[str]:
    """Drop a trailing bare prompt glyph so body-append detection is clean.

    Args:
        lines: Meaningful activity lines (may end with ``>`` / ``›`` / ``❯``).

    Returns:
        Body lines only; empty list when the pane is prompt-only.
    """
    if not lines:
        return []
    if _BARE_PROMPT_LINE_RE.match(lines[-1].strip()):
        return list(lines[:-1])
    return list(lines)


def is_agent_write_change(
    previous_lines: list[str],
    current_lines: list[str],
    *,
    empty_prompt_present: bool = False,
    seen_body_lines: set[str] | frozenset[str] | None = None,
) -> bool:
    """Return whether a pane-line change looks like agent output, not a scroll.

    Thin wrapper delegating to _is_agent_write_change_impl.
    Parameters: previous_lines, current_lines, empty_prompt_present, seen_body_lines.
    Returns: the _is_agent_write_change_impl result.
    """
    print(f"previous_lines={previous_lines}, current_lines={current_lines}, empty_prompt_present={empty_prompt_present}, seen_body_lines={seen_body_lines}", file=sys.stderr)
    _result = _is_agent_write_change_impl(previous_lines, current_lines, empty_prompt_present=empty_prompt_present, seen_body_lines=seen_body_lines)
    print(_result, file=sys.stderr)
    return _result

def _is_agent_write_change_impl(
    previous_lines: list[str],
    current_lines: list[str],
    *,
    empty_prompt_present: bool = False,
    seen_body_lines: set[str] | frozenset[str] | None = None,
) -> bool:
    """Return whether a pane-line change looks like agent output, not a scroll.

    Sticky-prompt TUIs keep an empty ``>`` while the user scrolls history, so the
    visible body near the box changes even though the agent wrote nothing. A
    naive full-capture hash treats that as a write and flips DONE back to
    RUNNING.

    Scroll **up** typically introduces older lines above a retained run (no
    trailing append). Scroll **down** / return-to-live-bottom re-shows lines
    that were already on screen earlier in the session; those must not count as
    writes either. Real agent output appends body lines that have **never** been
    observed for the session (``seen_body_lines``).

    Args:
        previous_lines: Prior ``activity_content_lines`` sample.
        current_lines: Latest ``activity_content_lines`` sample.
        empty_prompt_present: Whether a live input box is visible. When True and
            there is no retained body run, treat total replacement as scroll
            (browse history). When False, total replacement counts as a write
            (mid-stream full redraw without a settled empty prompt).
        seen_body_lines: Body lines observed earlier in this session. Trailing
            lines already in this set are treated as scroll-revealed history,
            not agent writes. When omitted, only the previous sample body is
            treated as known (scroll-down may false-positive without session
            state — callers that gate last-write must pass the accumulator).

    Returns:
        True when the change should refresh ``last_write_at``.
    """
    if not previous_lines or previous_lines == current_lines:
        return False
    prev_body = _body_lines_without_bare_prompt(previous_lines)
    curr_body = _body_lines_without_bare_prompt(current_lines)
    if prev_body == curr_body:
        return False
    known = set(seen_body_lines) if seen_body_lines is not None else set(prev_body)
    # Always treat the previous sample as known even if the accumulator lagged.
    known.update(prev_body)

    if not prev_body:
        # Seed had only a prompt; body that has never been seen is an agent write.
        if not curr_body:
            return False
        return any(line not in known for line in curr_body)
    if not curr_body:
        return False

    # Longest suffix of prev_body that occurs contiguously in curr_body.
    best_len = 0
    best_at = -1
    for start in range(len(prev_body)):
        suffix = prev_body[start:]
        n = len(suffix)
        if n == 0 or n < best_len:
            continue
        limit = len(curr_body) - n + 1
        for j in range(max(limit, 0)):
            if curr_body[j : j + n] == suffix:
                best_len = n
                best_at = j
                break
        if best_len == len(prev_body):
            break

    if best_len == 0:
        # No ordered body overlap. Empty-prompt browse → scroll-stable; mid-stream
        # full redraw without a settled prompt → treat as write only when the
        # replacement introduces never-seen body lines.
        if empty_prompt_present:
            is_write = False
        else:
            is_write = any(line not in known for line in curr_body)
        logger.debug(
            "pane activity classify overlap=0 empty_prompt=%s write=%s",
            empty_prompt_present,
            is_write,
        )
        return is_write

    trailing = curr_body[best_at + best_len :]
    if not trailing:
        # New material only above the retained run (scroll up) or pure shrink.
        logger.debug("pane activity classify retained=%s trailing=0 write=False", best_len)
        return False
    # True append: trailing material includes a line never seen this session.
    # Scroll-down re-shows prior live-bottom lines that are already in ``known``.
    if any(line not in known for line in trailing):
        logger.debug(
            "pane activity classify retained=%s trailing_unseen write=True",
            best_len,
        )
        return True
    logger.debug(
        "pane activity classify retained=%s trailing_seen_or_reshuffle write=False",
        best_len,
    )
    return False


def pane_write_fingerprint(pane_text: str) -> str:
    """Hash draft-stripped meaningful pane content for change detection.

    Live text-box draft edits are stripped before hashing so typing into the
    agent input box does not look like the agent actively writing — otherwise
    each keystroke refreshed the last-write instant and held the run on
    RUNNING (yellow) until typing paused, instead of showing DRAFT.

    A changed fingerprint alone is not enough to refresh last-write: in-app
    scrolls also change the body. :func:`update_pane_activity` gates writes with
    :func:`is_agent_write_change` so scroll-only viewport shifts stay idle.

    Args:
        pane_text: Raw tmux pane capture.

    Returns:
        Hex SHA-256 of the draft-stripped meaningful content.
    """
    meaningful = "\n".join(activity_content_lines(pane_text))
    return hashlib.sha256(meaningful.encode("utf-8")).hexdigest()


def _seen_body_from_state(raw: object) -> set[str]:
    """Coerce stored session body-line history into a set of strings.

    Args:
        raw: Value from activity state (``seen_body`` list or missing).

    Returns:
        Set of previously observed body lines for write-vs-scroll classification.
    """
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if str(item)}


def update_pane_activity(
    session: str,
    pane_text: str,
    *,
    now: datetime,
    state: dict[str, dict[str, Any]] | None = None,
) -> datetime | None:
    """Update per-session activity state; return last write instant when known.

    Scroll-only viewport changes (up, down, or return-to-live-bottom) update the
    stored content fingerprint and expand the session-seen body line set but do
    **not** refresh ``last_write_at``, so a quiet DONE session stays DONE while
    the user browses history. Real agent appends of never-seen body lines still
    set last-write.

    Args:
        session: Live ``acc-*`` tmux session name.
        pane_text: Latest pane capture.
        now: Reference clock.
        state: Mutable activity map (defaults to module-level store).

    Returns:
        Last observed write instant for the session, or ``None``.
    """
    store = _pane_activity if state is None else state
    name = (session or "").strip()
    if not name:
        return None
    lines = activity_content_lines(pane_text)
    body = _body_lines_without_bare_prompt(lines)
    fingerprint = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    previous = store.get(name) or {}
    last_fp = str(previous.get("fingerprint") or "")
    last_at = parse_iso_timestamp(previous.get("last_write_at"))
    prev_lines = previous.get("lines")
    if not isinstance(prev_lines, list):
        prev_lines = []
    prev_lines = [str(item) for item in prev_lines]
    seen_body = _seen_body_from_state(previous.get("seen_body"))
    # Include prior sample body so classification works even before seen_body
    # was persisted (older process state / first post-seed sample).
    seen_body.update(_body_lines_without_bare_prompt(prev_lines))

    def _persist(*, last_write_value: object) -> None:
        """Store the merged pane observation for this agent under the current fingerprint."""
        merged_seen = sorted(seen_body | set(body))
        store[name] = {
            "fingerprint": fingerprint,
            "lines": lines,
            "seen_body": merged_seen,
            "last_write_at": last_write_value,
        }

    if not last_fp:
        # First observation seeds content only — never invent activity.
        _persist(last_write_value=previous.get("last_write_at"))
        logger.debug("pane activity seed session=%s lines=%s", name, len(lines))
        return last_at
    if fingerprint != last_fp:
        # Sticky prompt chrome (empty or draft) means a settled input box is up;
        # mid-stream panes without that region may full-redraw as a write.
        empty_prompt = live_text_box_present(pane_text)
        if is_agent_write_change(
            prev_lines,
            lines,
            empty_prompt_present=empty_prompt,
            seen_body_lines=seen_body,
        ):
            last_at = now.astimezone(timezone.utc)
            _persist(last_write_value=last_at.isoformat())
            logger.debug("pane activity write session=%s", name)
            return last_at
        # Scroll / non-write body change: remember content, keep last_write.
        _persist(last_write_value=previous.get("last_write_at"))
        logger.debug("pane activity scroll-stable session=%s", name)
        return last_at
    return last_at


def load_attention_pulse_at(
    *,
    state_dir: Path | None = None,
    now: datetime | None = None,
    ttl_seconds: float = DEFAULT_ATTENTION_TTL_SECONDS,
) -> dict[str, datetime]:
    """Return note_id → newest in-TTL attention pulse instant."""
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    path = (state_dir or default_state_dir()) / ATTENTION_PULSES_FILENAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return {}
    pulses = raw.get("pulses") if isinstance(raw, dict) else None
    if not isinstance(pulses, list):
        return {}
    ttl = max(float(ttl_seconds), 1.0)
    latest: dict[str, datetime] = {}
    for entry in pulses:
        if not isinstance(entry, dict):
            continue
        note_id = str(entry.get("note_id") or "").strip()
        at = parse_iso_timestamp(entry.get("at"))
        if not note_id or at is None:
            continue
        if (reference - at).total_seconds() > ttl:
            continue
        previous = latest.get(note_id)
        if previous is None or at > previous:
            latest[note_id] = at
    return latest
