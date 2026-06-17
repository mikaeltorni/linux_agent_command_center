#!/usr/bin/env python3
"""Goal-completion detection for Local/Qwen agent turns.

Local Codex (Qwen) models on the current local backend sometimes end a turn
before the requested task is actually finished — the turn simply stops. Codex
emits a single ``task_complete`` event for *every* turn end, so that lone event
cannot tell a genuine completion apart from a premature stop: the END hook and
the INTERRUPTION hook look identical on the wire.

This module implements the workaround the project calls "goal mode": every Local
turn runs as if launched with ``-g`` so the agent is told to finish its final
console message with one specific marker line — the END hook — only when the
whole goal is done. When a turn ends we inspect that final message:

  * the END hook (the marker) is present  -> the goal is achieved; stop.
  * the END hook is absent                -> treat the stop as an INTERRUPTION
    and automatically continue the session.

When the marker discipline cannot separate the two cases (e.g. a small model
never learned to emit the marker), :func:`classify_turn_end` falls back to a
conservative textual "goal achieved" heuristic on the last console message so a
genuinely finished turn is not looped forever.

Pure logic only: no I/O, no third-party deps, fully unit-tested.
"""

from __future__ import annotations

import re


# --- The "specific hook" ----------------------------------------------------

# The END hook. The agent is instructed to print this, on its own final line,
# only when the entire goal is complete. Its absence is the INTERRUPTION hook.
GOAL_ACHIEVED_MARKER = "[[GOAL_ACHIEVED]]"

# Canonical token the marker normalizes to (markdown/punctuation stripped).
_MARKER_TOKEN = "GOAL_ACHIEVED"

# How many trailing non-empty lines to scan for the marker. Requiring it near
# the end avoids false positives when the agent merely quotes the instruction
# mid-message ("end with [[GOAL_ACHIEVED]] when done").
_MARKER_TAIL_LINES = 4


# --- Decisions --------------------------------------------------------------

# Returned by classify_turn_end(): the goal is done, stop the loop.
DECISION_ACHIEVED = "achieved"
# Returned by classify_turn_end(): the turn stopped early, continue the session.
DECISION_CONTINUE = "continue"


# --- Heuristic phrasing (fallback only) -------------------------------------

# Strong "the work is finished" phrasing. Used only when no marker is present.
_COMPLETE_PATTERNS = [
    r"\bgoal (?:is |was )?(?:fully |now )?(?:complete|completed|achieved|done|met)\b",
    r"\btask (?:is |was )?(?:fully |now )?(?:complete|completed|done|finished)\b",
    r"\beverything (?:is |was )?(?:now )?(?:complete|completed|done|working|in place)\b",
    r"\ball (?:done|complete|completed|tests pass(?:ing|ed)?)\b",
    r"\b(?:implemented|completed|built|finished) and (?:deployed|verified|tested|installed)\b",
    r"\bsuccessfully (?:completed|implemented|finished|deployed|verified)\b",
    r"\bnothing (?:left|else|more) (?:to do|remains)\b",
]

# In-progress phrasing that overrides any completion phrasing above: if the
# agent is still narrating next steps, the turn is not done.
_INPROGRESS_PATTERNS = [
    r"\b(?:i'?ll|i will|let me|now i'?ll|next,? i|i'?m going to|going to)\b",
    r"\b(?:continuing|still need|still have|remaining|next steps?|to ?do|todo)\b",
    r"\bnot (?:yet )?(?:done|finished|complete|completed|working)\b",
    r"\b(?:will|need to|should) (?:now |then )?(?:continue|implement|add|fix|update|run)\b",
]

_COMPLETE_RE = [re.compile(pattern, re.IGNORECASE) for pattern in _COMPLETE_PATTERNS]
_INPROGRESS_RE = [re.compile(pattern, re.IGNORECASE) for pattern in _INPROGRESS_PATTERNS]


# --- Injected instruction & continuation prompt -----------------------------

def goal_instruction_block() -> str:
    """Return the goal-mode instruction appended to a Local launch prompt.

    Teaches the model the END-hook discipline this module relies on: keep
    working until the goal is genuinely finished, then close the final message
    with the marker on its own line.

    Returns:
        The instruction text (no surrounding blank lines).
    """
    return (
        "[Goal mode] Keep working until this entire task is fully complete — do "
        "not stop after a single step or to ask whether to continue. When, and "
        "only when, everything is done and verified, end your final message "
        f"with this exact line on its own:\n{GOAL_ACHIEVED_MARKER}\n"
        "If you have not finished, do NOT output that line; keep going instead."
    )


def continuation_prompt() -> str:
    """Return the prompt used to auto-resume a turn that stopped too early.

    Returns:
        A short nudge restating the END-hook discipline.
    """
    return (
        "You stopped before the goal was complete. Continue working from where "
        "you left off until the entire task is fully done and verified. When "
        f"everything is finished, end your final message with {GOAL_ACHIEVED_MARKER} "
        "on its own line. Do not output that line until you are truly done."
    )


# --- Marker detection -------------------------------------------------------

def _normalize_marker_line(line: str) -> str:
    """Reduce a line to its bare alphanumeric/underscore token, uppercased.

    Strips markdown emphasis, brackets, backticks and surrounding whitespace so
    ``**[[GOAL_ACHIEVED]]**`` and `` `goal_achieved` `` both normalize to the
    canonical token.

    Args:
        line: A single line of agent output.

    Returns:
        The normalized token (e.g. ``"GOAL_ACHIEVED"``), possibly empty.
    """
    return re.sub(r"[^A-Za-z_]", "", line).upper()


def _line_ends_with_goal_marker(line: str) -> bool:
    """Return whether a short final answer ends with the marker token.

    Some Local models emit tiny final answers like ``Hi! [[GOAL_ACHIEVED]]``
    despite being instructed to put the hook on its own line. Accept that shape
    while still rejecting instructional prose such as "end with ...".
    """
    if _normalize_marker_line(line) == _MARKER_TOKEN:
        return True
    stripped = line.strip()
    if not re.search(r"(?:\[\[\s*)?goal_achieved(?:\s*\]\])?(?:[`*_~\s.!?]*)$", stripped, re.IGNORECASE):
        return False
    prefix = re.split(r"(?:\[\[\s*)?goal_achieved", stripped, maxsplit=1, flags=re.IGNORECASE)[0]
    if re.search(r"\b(?:end|finish|finished|final|line|output|print|emit|marker|hook|when|until|only|must|should|do not)\b", prefix, re.IGNORECASE):
        return False
    return len(prefix.strip()) <= 80


def message_has_goal_marker(text: str | None) -> bool:
    """Return whether ``text`` ends with the goal-achieved END hook.

    Only the last few non-empty lines are inspected, and a line counts as the
    marker only if it consists essentially of the marker token. This keeps a
    quoted instruction earlier in the message from being mistaken for the hook.

    Args:
        text: The agent's final console message.

    Returns:
        True when the END hook is present near the end of the message.
    """
    if not text:
        return False
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines[-_MARKER_TAIL_LINES:]:
        if _line_ends_with_goal_marker(line):
            return True
    return False


def strip_goal_marker(text: str | None) -> str:
    """Return ``text`` with any standalone goal-achieved marker line removed.

    Useful when announcing or displaying the agent's final message so the
    internal hook is not spoken or shown.

    Args:
        text: The agent's final console message.

    Returns:
        The message without marker-only lines (other content untouched).
    """
    if not text:
        return ""
    kept = [
        line
        for line in text.splitlines()
        if _normalize_marker_line(line) != _MARKER_TOKEN
    ]
    return "\n".join(kept).strip()


# --- Heuristic completion detection -----------------------------------------

def looks_complete(text: str | None) -> bool:
    """Conservatively guess whether ``text`` reads like a finished turn.

    Fallback for when the END hook is absent and we still must avoid looping a
    genuinely complete turn. In-progress phrasing always wins over completion
    phrasing, so a message that announces further work is never "complete".

    Args:
        text: The agent's final console message.

    Returns:
        True only when the message contains clear completion phrasing and no
        in-progress phrasing.
    """
    if not text or not text.strip():
        return False
    if any(pattern.search(text) for pattern in _INPROGRESS_RE):
        return False
    return any(pattern.search(text) for pattern in _COMPLETE_RE)


# --- Top-level classification ----------------------------------------------

def classify_turn_end(
    last_agent_message: str | None,
    *,
    goal_active: bool = True,
    allow_heuristic: bool = True,
) -> str:
    """Classify a completed Local turn as achieved or needing continuation.

    Differentiates the END hook from the INTERRUPTION hook:

      1. END hook present  -> :data:`DECISION_ACHIEVED`.
      2. No message at all -> :data:`DECISION_CONTINUE` (nothing was produced).
      3. No hook, but the text reads as complete (heuristic fallback, only when
         ``allow_heuristic``) -> :data:`DECISION_ACHIEVED`.
      4. Otherwise          -> :data:`DECISION_CONTINUE` (premature stop).

    Args:
        last_agent_message: The agent's final console message for the turn.
        goal_active: When False, goal mode is off and every turn is treated as
            achieved (no continuation is ever requested).
        allow_heuristic: When False, only the explicit END hook can yield
            :data:`DECISION_ACHIEVED`.

    Returns:
        :data:`DECISION_ACHIEVED` or :data:`DECISION_CONTINUE`.
    """
    if not goal_active:
        return DECISION_ACHIEVED
    text = (last_agent_message or "").strip()
    if message_has_goal_marker(text):
        return DECISION_ACHIEVED
    if not text:
        return DECISION_CONTINUE
    if allow_heuristic and looks_complete(text):
        return DECISION_ACHIEVED
    return DECISION_CONTINUE
