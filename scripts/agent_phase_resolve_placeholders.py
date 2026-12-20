"""scripts/agent_phase_resolve.py — placeholders slice.
"""
from __future__ import annotations


import re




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
