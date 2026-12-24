"""scripts/agent_phase_resolve.py — defaults slice.
"""
from __future__ import annotations


import re
from agent_model_catalog import CODEX_STATUS_EFFORTS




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
    r"^\s*⚠\s+Usage limit reached\b|"
    r"^\s*Continuing automatically\b.*·\s*esc to cancel\b|"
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
# Claude Code ends its own turn but keeps this line, without a timer, while the
# background agents it started are still working. It resumes when they report.
_CLAUDE_BACKGROUND_WAIT_RE = re.compile(
    r"^\s*[✻✽✢✳✶∗*·]\s+Waiting for \d+ background agents? to finish\s*$",
    re.IGNORECASE,
)
# Claude lists those agents below its composer: "● main", then "◯ <type>  <task>".
_CLAUDE_AGENT_LIST_MAIN_RE = re.compile(r"^\s*(?:[❯›]\s*)?[●◯○]\s+main\s*$")
# A long list is cut short with counts of the hidden agents: "↓ 11 more".
_CLAUDE_AGENT_LIST_ROW_RE = re.compile(
    r"^\s*(?:(?:[❯›]\s*)?[●◯○]\s+\S|[↑↓]\s+\d+\s+more\s*$)"
)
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
    # Some builds paint "●" instead, the same glyph as transcript bullets; the
    # ellipsis plus counter is what separates the live spinner from those.
    # A status may precede the counter: "(running PostToolUse hook · 5m 0s · …)".
    re.compile(
        r"^\s*[✻✽✢✳✶∗*·●]\s+\S+…\s*\(\s*(?:[^()]*·\s*)?(?:\d+\s*[hms]|esc\b)",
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
    _CLAUDE_BACKGROUND_WAIT_RE,
)

# Claude's mode line below the composer offers the interrupt key only while a turn
# runs: "⏵⏵ bypass permissions on · 1 shell · esc to interrupt · ↓ to manage".
_CLAUDE_BUSY_MODE_RE = re.compile(r"(?:^|·)[ \t]*esc to interrupt[ \t]*(?:·|$)", re.MULTILINE)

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
# Claude Code ends a turn with "✻ Cooked for 3m 56s · done 1:37 AM" and picks a
# different verb each time. The glyph, duration and line end separate it from prose.
_CLAUDE_TURN_COMPLETED_RE = re.compile(
    r"^\s*[✻✽✢✳✶∗*·]\s+[^\W\d_]+ for\s+(?:\d+\s*[hms]\s*)+"
    r"(?:·\s*done\s+(?:(?:[A-Za-z]+\s+\d{1,2}|Yesterday|Today)\s+at\s+)?"
    r"\d{1,2}:\d{2}\s*[AP]M\s*)?$",
    re.IGNORECASE,
)
_TURN_COMPLETED_RES = (_CODEX_TURN_COMPLETED_RE, _CLAUDE_TURN_COMPLETED_RE)
