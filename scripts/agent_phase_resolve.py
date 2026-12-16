"""Pure agent lifecycle phase resolution for ACC-owned status publication.

Derives RUNNING / ATTN / DONE / DRAFT / STOPPED / INTERRUPTED from tracker
metadata, live tmux pane activity, and optional attention pulses. Shared by the
publisher (writes the consumer snapshot) and unit tests — no I/O.

Blocked STOPPED/INTERRUPTED detection reuses :mod:`stale_pane_monitor` so ACC
keeps a single blocked-phase state machine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from acc_logging_utils import get_logger, log_call
from agent_model_catalog import CODEX_STATUS_EFFORTS
from stale_pane_monitor import (
    interruption_has_resumed,
    INTERRUPTED_RUN_PHASE,
    STOPPED_RUN_PHASE,
    pane_run_phase,
)

logger = get_logger(__name__)

PHASE_INIT = "INIT"
PHASE_RUNNING = "RUNNING"
PHASE_ATTN = "ATTN"
PHASE_DONE = "DONE"
PHASE_DRAFT = "DRAFT"
PHASE_STOPPED = STOPPED_RUN_PHASE
PHASE_INTERRUPTED = INTERRUPTED_RUN_PHASE

# RUNNING reasons, named so consumers can tell *positive* run evidence from the
# change-inferred kind. The positive two saw the run itself: the CLI's in-flight
# footer, or a tracker-recorded turn writing to the pane. The others infer a run
# from the pane merely changing, which a session restore also does while it
# repaints its resumed transcript.
REASON_IN_FLIGHT_FOOTER = "in-flight-footer"
REASON_ACTIVE_TURN_PANE_WRITE = "active-turn-pane-write"
REASON_RECENT_PANE_ACTIVITY = "recent-pane-activity"
POSITIVE_RUN_EVIDENCE_REASONS = frozenset(
    {REASON_IN_FLIGHT_FOOTER, REASON_ACTIVE_TURN_PANE_WRITE}
)


@dataclass(frozen=True)
class LifecycleDecision:
    """Resolved phase together with the evidence that won precedence."""

    phase: str
    reason: str


def require_task_start(
    decision: LifecycleDecision, *, kind: str, active_turn: bool,
    task_seen: bool = False,
) -> LifecycleDecision:
    """Distinguish Codex initialization from an idle or completed task.

    Parameters: decision - resolved pane lifecycle; kind - agent runtime;
        active_turn - tracker flag set by the task-start event;
        task_seen - native or observed evidence of an earlier task in this pane.
    Returns: initialization before the first task, or the confirmed lifecycle.
    """
    print(f"decision={decision} kind={kind} active_turn={active_turn} task_seen={task_seen}")
    result = decision
    if kind == "codex" and not active_turn:
        if (not task_seen and decision.phase in {PHASE_RUNNING, PHASE_DONE}
                and decision.reason not in {
                    "completed-footer", "completed-hook", "rate-limit-reset",
                }):
            result = LifecycleDecision(PHASE_INIT, "awaiting-task-start")
        elif decision.phase == PHASE_RUNNING:
            result = LifecycleDecision(PHASE_DONE, "awaiting-task-start")
    print(result)
    return result


DEFAULT_IDLE_DONE_THRESHOLD_SECONDS = 0.75

# How long an idle run with a visible empty prompt must stay quiet before it is
# reported DONE.
#
# The agent CLIs keep their prompt box on screen *while they work*, so
# "empty box + no write since the last sample" is not by itself the end of a
# run. Pane activity is only observable once per monitor tick, and a tick that
# captures a dozen-plus live sessions over tmux takes several seconds, so ticks
# land ~6s apart under load. Declaring DONE off a single quiet sample therefore
# aliased: a busy agent that produced no *meaningful* pane change during one
# tick (a long tool call, quiet thinking, or output filtered as status chrome)
# read DONE on that tick and RUNNING again on the next. Because every session is
# sampled in the same tick, whole batches flipped together — repainting every
# Kitty outline and re-firing phrase_automation's ready cue each tick.
#
# 10s spans roughly two ticks, so one quiet sample no longer ends a run while a
# genuinely finished agent still settles to DONE promptly. Draft typing is still
# detected immediately: it is a positive signal checked before this grace.
DEFAULT_EMPTY_PROMPT_DONE_GRACE_SECONDS = 10.0
DEFAULT_INACTIVE_DONE_SECONDS = 120.0

_TEXT_BOX_LINE_RE = re.compile(r"^(?:[│┃]\s*)?([›❯>])\s*")
# Registry-backed provider names can include a slash or a marketing name.
# The composer and blank separator checks below identify the actual status row.
_CODEX_MODEL_STATUS_LINE_RE = re.compile(
    r"^(?:gpt[-\w. ]+|[\w][\w./:-]*|[\w][\w./: -]*(?=.+\s+·\s+))"
    r"\s+(?P<effort>" + "|".join(CODEX_STATUS_EFFORTS) + r")"
    r"(?:\s+(?:Fast|Flex|Priority))?(?:\s+·\s+.+)?$",
    re.IGNORECASE,
)
_TRAILING_STATUS_CHROME_RE = re.compile(
    r"(?:"
    r"Context\s+\d+%\s+left|"
    r"Weekly limit left:|"
    r"Goal achieved\s*\(|"
    r"bypass permissions|"
    r"Shift\+Tab:mode|"
    r"Ctrl\+x:shortcuts|"
    r"for agents|"
    r"^\?\s+for shortcuts(?:\s+⚠\s+\d+\s+warnings?\s+·\s+f2 to view)?$|"
    # Codex can omit the shortcuts hint and leave only this right-aligned row.
    r"^⚠\s+\d+\s+warnings?\s+·\s+f2 to view$|"
    r"^\s*─{8,}\s*$|"
    r"^\s*━{8,}\s*$|"
    r"^\s*[╭╮╯╰┌┐┘└][─━═\-╭╮╯╰┌┐┘└\s]*$|"
    r"^Earlier messages available\.|"
    r"^→:expand\b"
    r")",
    re.IGNORECASE,
)
_PRE_PROMPT_STATUS_RE = re.compile(
    r"^\s*•\s+You have \d+ usage limit resets? available\.",
    re.IGNORECASE,
)
_CHAT_BULLET_PREFIX_RE = re.compile(r"^[•◆◇◈▪\-\*]\s")

# Positive "a turn is in flight right now" markers the agent CLIs paint in the
# live footer between the transcript and the input box.
#
# Every other RUNNING signal in this module is *inferred from change*: a pane
# write, or fresh tracker activity. That inference fails for the most common
# shape of a long turn — the agent is thinking or waiting on one slow tool call,
# so the only thing moving on screen is the spinner's elapsed timer, which the
# publisher's fingerprint deliberately filters out as status chrome. Nothing
# "meaningful" is appended for minutes, the empty-prompt grace expires, and a
# demonstrably busy agent is reported DONE — which is how a fleet of working
# sessions rendered ``0`` running in the model status bar. These markers are
# read directly instead, so a visibly working pane is RUNNING no matter how long
# its output has been quiet.
_TURN_IN_PROGRESS_RES = (
    # Codex family (codex/qwen/nvidia/openrouter share the codex TUI):
    #   "• Working (17s • esc to interrupt) · 1 background terminal running"
    #   "◦ Waiting for background terminal (1m 15s • esc to interrupt)"
    # The elapsed timer before the hint keeps prose that merely mentions the
    # key ("press esc to interrupt a run") from reading as busy.
    re.compile(
        r"^\s*[•◦]\s+\S.*\((?P<elapsed>(?:\d+\s*[hms]\s*)+)[•·]\s*esc to interrupt",
        re.IGNORECASE,
    ),
    # Claude Code: "✻ Lollygagging… (52s · ↓ 1.0k tokens · thinking …)" or
    # "✻ Working… (esc to interrupt)". The ellipsis marks an *ongoing* verb; a
    # finished turn's summary reads "✻ Churned for 14m 28s" — no ellipsis and no
    # parenthesized counter — so it must not match here.
    re.compile(
        r"^\s*[✻✽✢✳✶∗*·]\s+\S+…\s*\(\s*(?:\d+\s*[hms]|esc\b)",
        re.IGNORECASE,
    ),
    # Vibe paints a braille spinner and an elapsed timer inside parentheses.
    # Require the native interrupt hint to distinguish this from Grok's timer
    # and keep the shared footer boundary for transcript history.
    re.compile(
        r"^\s*[⠁-⣿]+\s+\S.*?…\s*\(\s*(?:\d+\s*[hms]\s*)+"
        r"Esc/Ctrl\+C to interrupt\)",
        re.IGNORECASE,
    ),
    # Grok CLI, which has its own TUI rather than the codex one:
    #   "⠸ Thinking… 15s                              5m5s ⇣79.7k [stop]"
    #   "⠋ Responding… 0.4s                          5m47s ⇣103k [stop]"
    #   "⠦ Subagent (goal plan writer): Thinking… 2m41s  2m41s ⇣1.48k [stop]"
    # A braille spinner glyph, an ongoing verb (a subagent writes its own label
    # before that verb), then this turn's elapsed counter, compact ("2m41s") or
    # spaced. Grok never prints an "esc to interrupt" hint, so the codex pattern
    # above never matched and a thinking Grok settled to DONE behind its empty
    # prompt box. Its transcript echoes the same verb without the spinner or the
    # counter ("┃ ◆ Thinking…"), so both are required here.
    re.compile(
        r"^\s*[⠀-⣿]\s+\S.*?…\s*(?:\d+(?:\.\d+)?\s*[hms]\s*)+",
        re.IGNORECASE,
    ),
)

# Only the tail of a capture is the live footer; earlier lines are transcript
# history that can quote a spinner verbatim. tmux includes unused screen rows
# after compact TUIs, so trim trailing whitespace before measuring this tail.
_TURN_IN_PROGRESS_TAIL_LINES = 15
# Codex has used both "─ Worked for 3m ─" and "Worked for 5m 40s · 1:33 AM".
# Require duration units and footer punctuation so ordinary prose cannot end a run.
_CODEX_TURN_COMPLETED_RE = re.compile(
    r"^\s*(?:[─━-]+\s*)?Worked for\s+(?:\d+\s*[hms]\s*)+"
    r"(?:[─━-]|·\s*(?:(?:[A-Za-z]+\s+\d{1,2}|Yesterday|Today)\s+at\s+)?"
    r"\d{1,2}:\d{2}\s*[AP]M|$)",
    re.IGNORECASE,
)


def _pane_footer_lines(pane_text: str) -> list[str]:
    """Return the bounded footer above unused trailing tmux screen rows.

    Parameters: pane_text - raw pane capture including blank screen padding.
    Returns: at most fifteen footer lines, excluding Vibe's composer and its chrome.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    lines = (pane_text or "").rstrip().splitlines()
    vibe = _vibe_composer_region(lines)
    if vibe is not None:
        lines = lines[:vibe[0]]
    result = lines[-_TURN_IN_PROGRESS_TAIL_LINES:]
    print(result)
    return result


def pane_completed_footer(pane_text: str) -> str:
    """Return the latest final footer text, or empty if a newer spinner wins.

    The marker identifies a completed turn across redraws, so replaying an old
    footer while starting another turn cannot signal a new completion.

    Parameters: pane_text - raw pane capture with its live footer.
    Returns: latest completion marker, or empty text if no current finish exists.
    """
    print(f"pane_text={pane_text}")
    tail = _pane_footer_lines(pane_text)
    for line in reversed(tail):
        if _CODEX_TURN_COMPLETED_RE.search(line):
            result = line.strip()
            print(result)
            return result
        if any(pattern.search(line.rstrip()) for pattern in _TURN_IN_PROGRESS_RES):
            print("")
            return ""
    print("")
    return ""


def pane_turn_completed(pane_text: str) -> bool:
    """Return whether the latest turn marker is Codex's final footer."""
    return bool(pane_completed_footer(pane_text))


def pane_turn_in_progress(pane_text: str) -> bool:
    """Return whether the pane footer shows an in-flight agent turn.

    Parameters: pane_text - live pane capture, footer and blank padding included.
    Returns: ``True`` when a spinner/interrupt-hint line for a running turn is
        visible in the captured footer.
    """
    print(f"pane_text={pane_text}")
    for line in reversed(_pane_footer_lines(pane_text)):
        stripped = line.rstrip()
        if not stripped:
            continue
        if _CODEX_TURN_COMPLETED_RE.search(stripped):
            print(False)
            return False
        if any(pattern.search(stripped) for pattern in _TURN_IN_PROGRESS_RES):
            print(True)
            return True
    print(False)
    return False


def codex_footer_elapsed_seconds(pane_text: str) -> int | None:
    """Read the live Codex-family footer's elapsed counter, if present.

    Only the same footer shape used by :func:`pane_turn_in_progress` qualifies;
    transcript prose and a finished turn have no run counter to infer from.

    Parameters: pane_text - raw pane capture with its live footer.
    Returns: live Codex footer elapsed seconds, or None without a running marker.
    """
    print(f"pane_text={pane_text}")
    tail = _pane_footer_lines(pane_text)
    for line in reversed(tail):
        if _CODEX_TURN_COMPLETED_RE.search(line):
            print(None)
            return None
        match = _TURN_IN_PROGRESS_RES[0].search(line.rstrip())
        if match is None:
            continue
        units = re.findall(r"(\d+)\s*([hms])", match.group("elapsed"), re.IGNORECASE)
        if units:
            multipliers = {"h": 3600, "m": 60, "s": 1}
            result = sum(int(value) * multipliers[unit.lower()] for value, unit in units)
            print(result)
            return result
    print(None)
    return None


# Claude Code's session-goal status line, e.g. "◎ /goal active (19m)", painted
# right-aligned while a session-scoped goal hook is armed. Mirrors
# ``phrase_automation``'s ``agent_monitor.stale_pane._GOAL_STATUS_LINE_RE`` so
# both surfaces agree on when a run is goal-driven. Anchoring on the glyph plus
# the parenthesised age keeps prose that merely mentions ``/goal`` — a prompt,
# a transcript line, this very comment — from counting.
_GOAL_STATUS_LINE_RE = re.compile(
    r"^[^\S\n]*◎[^\S\n]*/goal[^\S\n]+active[^\S\n]*\(",
    re.MULTILINE,
)


def pane_has_active_goal(pane_text: str) -> bool:
    """Return whether the pane shows the ``/goal`` Stop-hook status line.

    Args:
        pane_text: Live pane capture for the terminal's session.

    Returns:
        ``True`` when a goal is currently being pursued in that pane.
    """
    if not pane_text:
        return False
    return bool(_GOAL_STATUS_LINE_RE.search(pane_text))


# Corner/junction glyphs that open and close a drawn box border.
_BOX_CORNER_CHARS = "╭╮╯╰┌┐┘└├┤╞╡"
# Horizontal rule glyphs used to draw the border between those corners.
_BOX_RULE_CHARS = "─━═╌╍╴╶"
_BOX_RULE_RUN_RE = re.compile(rf"[{_BOX_RULE_CHARS}]{{8,}}")


def _is_box_border_line(line: str) -> bool:
    """Return whether a line is a drawn box border, label included.

    The bare-rule patterns in ``_TRAILING_STATUS_CHROME_RE`` only match borders
    made purely of corners and rules. Grok closes its live input box with the
    model and approval mode written *into* the bottom border, e.g.::

        ╰──────────────── Grok 4.5 (high) · always-approve ─╯

    That embedded label defeats a pure-border match, so the border survived
    chrome filtering, was pulled inside the input-box region, and was returned
    as draft body — leaving every Grok run permanently reported as DRAFT even
    with an empty prompt. Anchoring on "opens with a corner, closes with a
    corner or rule, and carries a long rule run" recognizes the decorated form
    while never matching typed prose.

    Args:
        line: Single pane line, leading/trailing whitespace tolerated.

    Returns:
        ``True`` when the line is box chrome rather than user-entered text.
    """
    stripped = line.strip()
    if len(stripped) < 2:
        return False
    if stripped[0] not in _BOX_CORNER_CHARS:
        return False
    if stripped[-1] not in _BOX_CORNER_CHARS + _BOX_RULE_CHARS:
        return False
    return bool(_BOX_RULE_RUN_RE.search(stripped))


def _is_trailing_status_chrome(line: str) -> bool:
    """Return True when a line is footer chrome rather than agent output.

    Args:
        line: One raw terminal line captured from a pane.

    Returns:
        True for blank lines, box borders, rules, and status/context footers.
    """
    stripped = line.strip()
    if not stripped:
        return True
    if (
        _TRAILING_STATUS_CHROME_RE.search(stripped)
        or _CODEX_MODEL_STATUS_LINE_RE.fullmatch(stripped)
    ):
        return True
    if _is_box_border_line(stripped):
        return True
    if re.fullmatch(r"[─━═\-─]{8,}", stripped):
        return True
    if stripped.count("·") >= 2 and re.search(
        r"(?:Context|tokens|used|always-approve|\bhigh\b|\bmedium\b|\blow\b)",
        stripped,
        re.IGNORECASE,
    ):
        return True
    if stripped.count("|") >= 2 and re.search(
        r"(?:/\$?\d|/1\.0M|context|\$\d|\bmedium\b|\bhigh\b|\blow\b|\+\d)",
        stripped,
        re.IGNORECASE,
    ):
        return True
    if "Ctrl+" in stripped and "│" in stripped:
        return True
    return False


def _looks_like_agent_output_line(line: str) -> bool:
    """Return True when a line looks like agent chat output, not user chrome.

    Args:
        line: One raw terminal line captured from a pane.

    Returns:
        True when the line matches a known agent bullet or status prefix.
    """
    stripped = line.strip()
    if not stripped:
        return False
    if _CHAT_BULLET_PREFIX_RE.match(stripped):
        return True
    if _PRE_PROMPT_STATUS_RE.match(stripped):
        return True
    if re.match(r"^\s*✻\s", stripped) or re.match(r"^\s*◎\s", stripped):
        return True
    if re.match(r"^\s*•\s+(?:Working|Waiting|Continuing)\b", stripped, re.IGNORECASE):
        return True
    if re.match(r"^\s*■\s", stripped):
        return True
    return False


def _is_codex_post_composer_footer_line(line: str) -> bool:
    """Return whether a line belongs to Codex's compact footer below the composer.

    Args:
        line: One captured pane line.

    Returns:
        True for the GPT model and reasoning summary or its warning row.
    """
    stripped = line.strip()
    return bool(
        _CODEX_MODEL_STATUS_LINE_RE.fullmatch(stripped)
        or stripped.startswith("⚠")
    )


def _codex_composer_region_before_footer(
    lines: list[str], *, prompt_index: int, bottom: int
) -> tuple[int, int] | None:
    """Find a composer block separated from Codex's compact footer by a blank.

    Args:
        lines: Captured pane lines, top to bottom.
        prompt_index: Candidate live prompt line.
        bottom: Last meaningful pane line.

    Returns:
        The composer bounds when a blank separates it from a recognized footer.
    """
    for separator in range(prompt_index + 1, bottom + 1):
        if lines[separator].strip():
            continue
        footer = [
            line.strip()
            for line in lines[separator + 1 : bottom + 1]
            if line.strip()
        ]
        has_model_status = any(
            _CODEX_MODEL_STATUS_LINE_RE.fullmatch(line) for line in footer
        )
        if footer and has_model_status:
            if all(_is_codex_post_composer_footer_line(line) for line in footer):
                return prompt_index, separator - 1
    return None


def _live_text_box_line_indices(lines: list[str]) -> tuple[int, int] | None:
    """Locate the live input box within a captured pane.

    Args:
        lines: Captured pane lines, top to bottom.

    Returns:
        ``(start, end)`` line indices of the input box, or None when no box is
        present in the capture.
    """
    bottom = len(lines) - 1
    while bottom >= 0:
        stripped = lines[bottom].strip()
        if not stripped or _is_trailing_status_chrome(stripped):
            bottom -= 1
            continue
        break
    if bottom < 0:
        return None

    prompt_index: int | None = None
    for index in range(bottom, -1, -1):
        stripped = lines[index].strip()
        if not stripped:
            if index < bottom:
                break
            continue
        if _TEXT_BOX_LINE_RE.match(stripped):
            prompt_index = index
            break
        if _looks_like_agent_output_line(stripped):
            return None
        continue
    if prompt_index is None:
        # Newer Codex panes place a compact model/diff footer and optional
        # warning row below a blank separator after the live composer. Search
        # only that recognizable short tail, then keep the footer out of the
        # draft region so a one-character composer is still the threshold.
        search_floor = max(0, bottom - 8)
        for index in range(bottom, search_floor - 1, -1):
            stripped = lines[index].strip()
            if not stripped or _is_codex_post_composer_footer_line(stripped):
                continue
            if _TEXT_BOX_LINE_RE.match(stripped):
                prompt_index = index
                break
            if _looks_like_agent_output_line(stripped):
                return None
            break
        if prompt_index is None:
            return None
        region = _codex_composer_region_before_footer(
            lines, prompt_index=prompt_index, bottom=bottom
        )
        if region is None:
            return None
        return region

    for index in range(prompt_index + 1, bottom + 1):
        if _looks_like_agent_output_line(lines[index]):
            return None
    return prompt_index, bottom


def codex_footer_reasoning_effort(pane_text: str) -> str:
    """Read the current effort from the Codex status line below its composer.

    Parameters: pane_text - captured text from a live Codex pane.
    Returns: lowercase effort label, or an empty string without a recognizable footer.
    """
    print(f"pane_text={pane_text}")
    lines = pane_text.splitlines()
    result = ""
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index].strip()
        match = _CODEX_MODEL_STATUS_LINE_RE.fullmatch(line)
        if match:
            composer = _live_text_box_line_indices(lines)
            gap = lines[composer[1] + 1 : index] if composer else []
            # The status row counts as a live footer when only chrome (blank,
            # rule or border lines) separates it from the composer; agent
            # output in the gap means the matched line is not the footer.
            if composer and gap and all(_is_trailing_status_chrome(part) for part in gap):
                result = match["effort"].lower()
            break
        if not (_is_trailing_status_chrome(line) or _is_codex_post_composer_footer_line(line)):
            break
    print(result)
    return result


# Grey hint text CLIs render inside an *empty* input box. A pane capture keeps
# the characters but drops the dim styling, so the hint is indistinguishable
# from typing unless matched by value.
_EMPTY_BOX_PLACEHOLDERS = frozenset(
    {
        # Antigravity displays this mode hint inside its empty composer.
        "accept-edits mode: file edits auto-approved (shift+tab to cycle)",
        "build anything",
        "how can i help?",
        "how can i help you today?",
        "ask anything",
        "send a message",
        # Codex TUI's rotating composer placeholders. Keep these exact: pane
        # capture drops their dim styling, making untouched hints otherwise
        # indistinguishable from a user draft.
        # Default hint also shown by resumed sessions after a reboot.
        "ask codex to do anything",
        "explain this codebase",
        "summarize recent commits",
        "implement {feature}",
        "find and fix a bug in @filename",
        "write tests for @filename",
        "improve documentation in @filename",
        "run /review on my current changes",
        "use /skills to list available skills",
        # Claude Code, when queued messages are waiting on an empty box.
        "press up to edit queued messages",
    }
)

# Claude Code renders a *randomized* prompt suggestion inside its empty input
# box, built from a fixed seed list where the file-path seeds are filled with
# real paths sampled from the repository (falling back to a literal
# ``<filepath>``). The suggestion is only drawn while the input is empty, so a
# body of this shape is always chrome — it vanishes on the first keystroke.
# The alternatives below mirror that seed list one-for-one; the ``.+`` groups
# are the interpolated file paths.
_PROMPT_SUGGESTION_RE = re.compile(
    r"^try \"(?:"
    r"fix lint errors"
    r"|fix typecheck errors"
    r"|how do i log an error\?"
    r"|create a util logging\.py that\.\.\."
    r"|how does .+ work\?"
    r"|refactor .+"
    r"|edit .+ to\.\.\."
    r"|write a test for .+"
    r")\"$"
)

# Claude Code's hint for an empty box that is addressed at a named subagent:
# ``Message @reviewer…`` (the name is truncated to 20 characters with U+2026).
_AGENT_MESSAGE_PLACEHOLDER_RE = re.compile(r"^message @\S.*…$")

_PLACEHOLDER_PATTERNS = (_PROMPT_SUGGESTION_RE, _AGENT_MESSAGE_PLACEHOLDER_RE)


def _is_empty_box_placeholder(body: str) -> bool:
    """Return whether a draft body is only a CLI's empty-box hint text.

    Matching is whole-body (case-insensitive) rather than prefix-based on
    purpose: every hint disappears the moment a real character is typed, so
    ``"Build anything that ships today"`` is genuine typing and must still
    register as a draft. Only the untouched hint is ignored. Interior
    whitespace is collapsed first so a hint that wrapped across box lines still
    matches.

    Args:
        body: Draft body already stripped of prompt glyph and box chrome.

    Returns:
        ``True`` when the body is placeholder chrome rather than user text.
    """
    normalized = " ".join(body.split()).casefold()
    if not normalized:
        return False
    if normalized in _EMPTY_BOX_PLACEHOLDERS:
        return True
    return any(pattern.match(normalized) for pattern in _PLACEHOLDER_PATTERNS)


# Vibe reserves the bottom row for the project and optional usage/context.
# Its composer sits between two rules, the top one labelled with the model
# and approval mode, or just the approval mode in a narrow pane.
_VIBE_COMPACT_APPROVAL_LABELS = ("accept edits", "auto approve", "smart approve", "ask", "custom")
_VIBE_COMPOSER_HEADER_RE = re.compile(
    r"─+ (?:.+ · [^─]+|" + "|".join(_VIBE_COMPACT_APPROVAL_LABELS) + r") ─+"
)
_VIBE_COMPOSER_BOTTOM_RE = re.compile(r"(?:─+|(?:─+ )?(?:\S+ )?navigate ─+)")
_VIBE_INPUT_START_RE = re.compile(r"^(?:>(?: |$)|[/!])")
_VIBE_SUGGESTION_TOP_RE = re.compile(r"┌─+┐")
_VIBE_SUGGESTION_BOTTOM_RE = re.compile(r"└─+┘")


def _vibe_composer_region(lines: list[str]) -> tuple[int, int, int] | None:
    """Locate Vibe's live input between the native rules at the end of the screen.

    Parameters: lines - visible pane rows, including leading indentation.
    Returns: start of editor chrome, first input row, and exclusive input end,
        or None if the capture has no native Vibe composer.
    """
    print(f"lines={object.__repr__(lines)}")
    status = len(lines) - 1
    while status >= 0 and not lines[status].strip():
        status -= 1
    end = status - 1
    if end < 2 or not _VIBE_COMPOSER_BOTTOM_RE.fullmatch(lines[end].rstrip()):
        print(None)
        return None
    start = end - 1
    while start > 0 and (not lines[start].strip() or lines[start].startswith("  ")):
        start -= 1
    chrome = start - 1
    if chrome < 0 or not _VIBE_INPUT_START_RE.match(lines[start]):
        print(None)
        return None
    header = lines[chrome].rstrip()
    compact_label = header.strip()
    compact = header.startswith(" ") and len(compact_label) >= 3 and any(
        label.startswith(compact_label) for label in _VIBE_COMPACT_APPROVAL_LABELS
    )
    if not compact and not _VIBE_COMPOSER_HEADER_RE.fullmatch(header):
        print(None)
        return None
    # Slash and mention suggestions appear directly above the editor and can
    # change with each key. Leave ordinary boxes in the conversation intact.
    if lines[start].removeprefix("> ").lstrip().startswith(("/", "@")):
        menu_bottom = chrome - 1
        if menu_bottom >= 0 and _VIBE_SUGGESTION_BOTTOM_RE.fullmatch(lines[menu_bottom].rstrip()):
            menu_top = menu_bottom - 1
            while menu_top >= 0 and lines[menu_top].startswith("│"):
                menu_top -= 1
            if menu_top >= 0 and _VIBE_SUGGESTION_TOP_RE.fullmatch(lines[menu_top].rstrip()):
                chrome = menu_top
    result = (chrome, start, end)
    print(result)
    return result


def live_text_box_draft_text(pane_text: str) -> str:
    """Return the live input text-box draft body without the prompt glyph.

    Box chrome, trailing status bars, and untouched empty-box placeholder hints
    are all excluded, so the result is non-empty only when the user has really
    typed something into the live input box.

    Parameters: pane_text - raw tmux pane capture.
    Returns: the typed draft body, or empty text when the input box is effectively empty.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    lines = [ln.rstrip() for ln in (pane_text or "").splitlines()]
    vibe = _vibe_composer_region(lines)
    if vibe is not None:
        _, start, end = vibe
        first = lines[start]
        if first == ">" or first.startswith("> "):
            first = first[1:].removeprefix(" ")
        continuation = [line.removeprefix("  ") for line in lines[start + 1 : end]]
        draft = "\n".join([first, *continuation]).strip()
        print(f"draft={object.__repr__(draft)}")
        return draft
    region = _live_text_box_line_indices(lines)
    if region is None:
        print("")
        return ""
    start, end = region
    parts: list[str] = []
    for index in range(start, end + 1):
        stripped = lines[index].strip()
        if not stripped or _is_trailing_status_chrome(stripped):
            continue
        match = _TEXT_BOX_LINE_RE.match(stripped)
        if match:
            body = stripped[match.end() :]
        else:
            body = stripped
        body = re.sub(r"\s*│\s*$", "", body).rstrip()
        if body:
            parts.append(body)
    draft = "\n".join(parts).strip()
    if _is_empty_box_placeholder(draft):
        print("")
        return ""
    print(f"draft={object.__repr__(draft)}")
    return draft


def strip_live_text_box_draft(pane_text: str) -> str:
    """Return pane text with the live text-box draft normalized to a bare prompt.

    Empty and non-empty drafts collapse to the same residual content, so typing
    into the input box does not change an activity fingerprint taken over the
    pane. Without this, every keystroke looked like the agent writing: the run
    read as freshly active (RUNNING/yellow) while the user typed and only
    settled to DRAFT once typing paused. History above the live box is kept so
    real agent output still changes the fingerprint.

    Parameters: pane_text - raw tmux pane capture.
    Returns: pane text with the draft body and Vibe's volatile composer chrome
        removed, keeping a bare prompt glyph.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    lines = [ln.rstrip() for ln in (pane_text or "").splitlines()]
    vibe = _vibe_composer_region(lines)
    if vibe is not None:
        result = "\n".join([*lines[:vibe[0]], ">"])
        print(f"pane={object.__repr__(result)}")
        return result
    region = _live_text_box_line_indices(lines)
    if region is None:
        result = pane_text or ""
        print(f"pane={object.__repr__(result)}")
        return result
    start, end = region
    prompt_glyph = ">"
    for index in range(start, end + 1):
        stripped = lines[index].strip()
        match = _TEXT_BOX_LINE_RE.match(stripped)
        if match:
            prompt_glyph = match.group(1)
            break
    # Keep a single empty prompt line so residual structure stays stable.
    new_lines = lines[:start] + [prompt_glyph] + lines[end + 1 :]
    result = "\n".join(new_lines)
    print(f"pane={object.__repr__(result)}")
    return result


def live_text_box_has_draft(pane_text: str) -> bool:
    """Return whether the live input text box holds non-whitespace draft text."""
    return bool(live_text_box_draft_text(pane_text))


def live_text_box_present(pane_text: str) -> bool:
    """Detect a visible live input prompt box.

    Parameters: pane_text - raw tmux pane capture.
    Returns: whether the capture contains the live composer.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    lines = [ln.rstrip() for ln in (pane_text or "").splitlines()]
    result = _vibe_composer_region(lines) is not None or _live_text_box_line_indices(lines) is not None
    print(result)
    return result


def parse_iso_timestamp(value: object) -> datetime | None:
    """Parse ISO timestamps into timezone-aware UTC datetimes."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def resolve_last_activity_at(
    record: dict[str, Any],
    *,
    now: datetime,
    tmux_last_write_at: datetime | None = None,
    default_to_now: bool = True,
) -> datetime | None:
    """Pick the newest activity timestamp for elapsed-time rendering.

    Args:
        record: Tracker agent record or registry row.
        now: Reference clock.
        tmux_last_write_at: Last observed pane write, when known.
        default_to_now: When True (the display default) an unknown activity
            instant renders as *now*. Phase resolution passes False instead:
            "nothing is known yet" is not evidence that the agent is working,
            and treating it as such made every terminal read RUNNING for a tick
            after a monitor restart, which started a timer for no reason.

    Returns:
        The newest known instant; ``now`` or None when nothing is known,
        depending on ``default_to_now``.
    """
    candidates: list[datetime] = []
    if tmux_last_write_at is not None:
        candidates.append(tmux_last_write_at.astimezone(timezone.utc))
    candidates.extend(
        value
        for value in (
            parse_iso_timestamp(record.get("active_started_at")),
            parse_iso_timestamp(record.get("ended_at")),
            parse_iso_timestamp(record.get("started_at")),
            parse_iso_timestamp(record.get("last_opened_at")),
        )
        if value is not None
    )
    if candidates:
        return max(candidates)
    return now.astimezone(timezone.utc) if default_to_now else None


def resolve_blocked_phase(
    agent: dict[str, Any] | None,
    *,
    pane_text: str = "",
) -> str | None:
    """Return STOPPED/INTERRUPTED when published or pane UI reports a block.

    Parameters: agent - tracker record; pane_text - capture for current banner verification.
    Returns: blocked phase; native aborts persist until a newer start, while pane-only banners clear after resumed output.
    """
    print(f"agent={agent} pane_text={pane_text}")
    record = agent or {}
    published = str(record.get("run_phase") or "").strip().upper()
    live = pane_run_phase(pane_text) if pane_text else None
    live_phase = live[0] if live else None

    if parse_iso_timestamp(record.get("native_interrupted_at")) and not interruption_has_resumed(record):
        # The native aborted end owns this turn even while history is visible
        # or tmux capture is unavailable. Only a newer start releases it.
        print(PHASE_INTERRUPTED)
        return PHASE_INTERRUPTED
    if interruption_has_resumed(record):
        if published == PHASE_INTERRUPTED:
            published = ""
        if live_phase == PHASE_INTERRUPTED:
            live_phase = None

    if published == PHASE_INTERRUPTED:
        if pane_text:
            if live_phase == PHASE_INTERRUPTED:
                print(PHASE_INTERRUPTED)
                return PHASE_INTERRUPTED
        else:
            print(PHASE_INTERRUPTED)
            return PHASE_INTERRUPTED
    if published == PHASE_STOPPED:
        # Published STOPPED holds while ACC has not cleared it; pane may lag.
        if not pane_text or live_phase in (None, PHASE_STOPPED):
            print(PHASE_STOPPED)
            return PHASE_STOPPED
    if live_phase in (PHASE_INTERRUPTED, PHASE_STOPPED):
        print(live_phase)
        return live_phase
    print(None)
    return None


@log_call(logger)
def resolve_lifecycle_decision(
    *,
    alive: bool,
    active_turn: bool = False,
    agent: dict[str, Any] | None = None,
    pane_text: str = "",
    last_activity_at: datetime | None = None,
    pane_write_at: datetime | None = None,
    now: datetime | None = None,
    attention: bool = False,
    attention_pulse_at: datetime | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    empty_prompt_done_grace_seconds: float = (
        DEFAULT_EMPTY_PROMPT_DONE_GRACE_SECONDS
    ),
) -> LifecycleDecision:
    """Resolve one agent terminal's lifecycle phase and winning evidence.

    Precedence: dead → DONE; blocked INTERRUPTED/STOPPED; in-flight turn footer
    → RUNNING; active turn with unsent composer text → RUNNING;
    unanswered ATTN (unless this terminal holds a typed draft);
    idle typed draft → DRAFT; fresh activity → RUNNING; empty live prompt → DONE;
    quiet active turn → RUNNING; otherwise DONE after inactive grace.

    The attention pulse deliberately sits below the two terminal-local signals:
    the pulse is raised per project, so it cannot distinguish the agent that
    actually asked from its siblings, while the footer and the input box
    describe this terminal alone.

    Args:
        alive: Whether the run still has a live turn or backing tmux session.
        active_turn: Tracker ``active_turn`` flag.
        agent: Tracker agent dict (for published ``run_phase``).
        pane_text: Live pane capture for blocked/draft/prompt detection.
        last_activity_at: Newest tracker or pane activity instant, or None when
            nothing has been observed yet (treated as idle, never as activity).
        pane_write_at: Last observed tmux pane write, if any.
        now: Reference clock; defaults to UTC now.
        attention: Whether an in-TTL attention pulse is active for this
            terminal's project. Ignored while the pane shows an in-flight turn
            or a typed draft.
        attention_pulse_at: Newest pulse instant when known.
        idle_done_threshold_seconds: Seconds without activity before short idle.
        inactive_done_seconds: Inactive-shell grace, or ``None`` to disable.
        empty_prompt_done_grace_seconds: Sustained quiet required before an idle
            run showing an empty prompt is reported DONE. Must span more than
            one monitor tick or busy runs flap DONE/RUNNING every tick.

    Returns:
        Immutable phase/reason decision. The reason is intentionally stable so
        snapshots and transition logs can explain a color without pane dumps.
    """
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    if not alive:
        return LifecycleDecision(PHASE_DONE, "session-dead")
    blocked = resolve_blocked_phase(agent, pane_text=pane_text)
    if blocked is not None:
        return LifecycleDecision(blocked, "blocked-state")
    # An attention pulse is *project*-scoped evidence: the notify side-channel
    # only knows the cwd/project of the hook that fired, so one agent's question
    # raises a pulse for every linked terminal of that project. It therefore
    # must never overrule this terminal's own on-screen state — otherwise a
    # whole workspace of siblings turns ATTN orange while they keep working.
    completed_at = parse_iso_timestamp((agent or {}).get("active_completed_at"))
    attention_active = attention and not (
        attention_pulse_at is not None
        and (
            (pane_write_at is not None and pane_write_at > attention_pulse_at)
            or (completed_at is not None and completed_at >= attention_pulse_at)
        )
    )
    # Codex keeps the live composer below a historical viewport. Its text
    # and old spinners are browsing evidence, not current agent output.
    if (
        not active_turn
        and re.search(r"^\s*↓ Back to bottom · esc\s*$", pane_text, re.MULTILINE)
        and not live_text_box_has_draft(pane_text)
    ):
        return LifecycleDecision(PHASE_DONE, "history-viewport")
    if pane_turn_in_progress(pane_text):
        # Positive on-screen evidence beats every change-inferred heuristic
        # below: the CLI only paints this footer while a turn is in flight, and
        # a quiet spinner must not decay to DONE (or to DRAFT behind an
        # untouched placeholder).
        logger.debug(
            "pane footer shows an in-flight turn; forcing %s", PHASE_RUNNING
        )
        return LifecycleDecision(PHASE_RUNNING, REASON_IN_FLIGHT_FOOTER)
    if active_turn and live_text_box_has_draft(pane_text):
        # The composer remains editable during tools, thinking, and redraws.
        # Unsent follow-up text is subordinate to the current turn for every
        # harness; it becomes a draft phase only after that turn ends.
        logger.debug("active turn keeps running with unsent composer text")
        return LifecycleDecision(PHASE_RUNNING, "active-turn-with-draft")
    if attention_active and live_text_box_has_draft(pane_text):
        # Unsent text in this terminal's input box means the user is already
        # here composing; a sibling's question must not repaint it as an
        # unanswered one. Fall through to the draft/idle ladder below.
        logger.debug("attention pulse ignored: this terminal holds a typed draft")
        attention_active = False
    if attention_active:
        return LifecycleDecision(PHASE_ATTN, "attention-pulse")
    started_at = parse_iso_timestamp((agent or {}).get("active_started_at"))
    fresh_start = (
        started_at is not None
        and (reference - started_at).total_seconds()
        <= max(float(empty_prompt_done_grace_seconds), 0.0)
    )
    if active_turn and not fresh_start and pane_turn_completed(pane_text):
        return LifecycleDecision(PHASE_DONE, "completed-footer")
    if last_activity_at is None:
        # Nothing has ever been observed on this terminal (a fresh monitor
        # process, or a session whose tracker record is gone). Silence is not
        # activity: treat it as maximally idle so the phases below decide from
        # what is actually on screen instead of reporting a run nobody saw.
        idle_seconds = float("inf")
    else:
        idle_seconds = max(
            (reference - last_activity_at.astimezone(timezone.utc)).total_seconds(),
            0.0,
        )
    has_draft = live_text_box_has_draft(pane_text)
    box_present = live_text_box_present(pane_text)
    # Confirmed typing should not wait for a recent-output grace to expire.
    # Actual in-flight footers and blocked states still win above this point.
    if has_draft:
        return LifecycleDecision(PHASE_DRAFT, "typed-draft")
    if idle_seconds <= max(float(idle_done_threshold_seconds), 0.0):
        return LifecycleDecision(PHASE_RUNNING, REASON_RECENT_PANE_ACTIVITY)
    if box_present:
        # The prompt box is on screen while the agent works too, so a single
        # quiet sample is not the end of a run. Require sustained quiet before
        # calling it DONE (see the grace constant for why this must span more
        # than one monitor tick).
        if idle_seconds <= max(float(empty_prompt_done_grace_seconds), 0.0):
            return LifecycleDecision(PHASE_RUNNING, "empty-prompt-grace")
        return LifecycleDecision(PHASE_DONE, "settled-empty-prompt")
    if not active_turn:
        if (
            inactive_done_seconds is not None
            and max(float(inactive_done_seconds), 0.0) <= idle_seconds
        ):
            return LifecycleDecision(PHASE_DONE, "inactive-shell-timeout")
        return LifecycleDecision(PHASE_RUNNING, "inactive-shell-grace")
    if pane_write_at is None:
        return LifecycleDecision(PHASE_DONE, "active-turn-without-pane-write")
    return LifecycleDecision(PHASE_RUNNING, REASON_ACTIVE_TURN_PANE_WRITE)


def resolve_lifecycle_phase(
    *,
    alive: bool,
    active_turn: bool = False,
    agent: dict[str, Any] | None = None,
    pane_text: str = "",
    last_activity_at: datetime | None = None,
    pane_write_at: datetime | None = None,
    now: datetime | None = None,
    attention: bool = False,
    attention_pulse_at: datetime | None = None,
    idle_done_threshold_seconds: float = DEFAULT_IDLE_DONE_THRESHOLD_SECONDS,
    inactive_done_seconds: float | None = DEFAULT_INACTIVE_DONE_SECONDS,
    empty_prompt_done_grace_seconds: float = (
        DEFAULT_EMPTY_PROMPT_DONE_GRACE_SECONDS
    ),
) -> str:
    """Resolve one agent terminal's phase, preserving the legacy string API.

    New publication code uses :func:`resolve_lifecycle_decision` so every color
    includes a diagnostic reason. Existing callers and integrations can keep
    consuming the phase-only helper without a compatibility change.
    """
    return resolve_lifecycle_decision(
        alive=alive,
        active_turn=active_turn,
        agent=agent,
        pane_text=pane_text,
        last_activity_at=last_activity_at,
        pane_write_at=pane_write_at,
        now=now,
        attention=attention,
        attention_pulse_at=attention_pulse_at,
        idle_done_threshold_seconds=idle_done_threshold_seconds,
        inactive_done_seconds=inactive_done_seconds,
        empty_prompt_done_grace_seconds=empty_prompt_done_grace_seconds,
    ).phase
