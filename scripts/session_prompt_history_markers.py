"""scripts/session_prompt_history.py — markers slice.
"""
from __future__ import annotations

import re
import sys
from tracker_sessions import BOOT_CONTINUATION_PROMPT, ensure_gui_session_env




VIBE_GOAL_PREFIX = "Goal: "


# Vibe persists the pre-agent hook result as a separate user text block.
_WORKFLOW_SUFFIX = re.compile(
    r"(?:^|\n+)(?:Use the assigned workflow path|Write the workflow tables now at your assigned path)"
    r" `/[^`\n]+\.md`\. "
    r"Start the selected workflow on (?:the first|every) task turn\. Selection is the invocation\. "
    r"[^\n]*`ACC_WORKFLOW_FILE` at startup\.[^\n]*resume its first unfinished action\."
    r"(?: During the turn, [^\n]*)?$"
)


_CLINE_USER_INPUT = re.compile(r'<user_input mode="(?:act|plan)">(.*)</user_input>', re.DOTALL)
_LEGACY_SKILL_SUFFIX = re.compile(
    r"(?:^|\n\n)Read the instructions: (?:[$/]general-programming-guidelines"
    r"|load general-programming-guidelines|# General Programming Guidelines\b.*?)"
    r" v\d+\.\d+(?:\.\d+)?(?: with the skill tool)? — they are mandatory for this task\.$",
    re.DOTALL,
)
_LEGACY_SKILL_PREFIX = re.compile(
    r"^(?:[$/]general-programming-guidelines|Load and follow the general-programming-guidelines "
    r"skill with the skill tool before starting this task\.)\n\n"
)


def _clean_history_prompt(text: str, kind: str, native_images: int = 0) -> str:
    """Remove recognized launch and provider wrappers from one extracted user turn.

    Parameters: text - extracted transcript or launch text; kind - native harness;
        native_images - number of native image blocks recorded with this turn.
    Returns: user text with internal formatting intact and visible image markers, or empty for an automatic turn.
    """
    print(f"text=<redacted length={len(text)}> kind={kind} native_images={native_images}", file=sys.stderr)
    text = text.strip()
    if kind == "cline" and (match := _CLINE_USER_INPUT.fullmatch(text)):
        text = match[1].strip()
    text = _WORKFLOW_SUFFIX.sub("", text).rstrip()
    # Only a final list of launch-generated path lines marks an image appendix.
    text, paths = split_image_appendix(text)
    marker = appendix_image_marker(paths) if paths else ""
    text = _LEGACY_SKILL_SUFFIX.sub("", text).rstrip()
    text = _LEGACY_SKILL_PREFIX.sub("", text)
    if marker:
        text = f"{text} {marker}".strip()
    if text:
        text = compact_context_images(text, include_tags=False)
    text = append_native_image_marker(text, native_images)
    if (text == BOOT_CONTINUATION_PROMPT or _is_codex_internal_content(text)
            or (kind == "grok" and text.startswith("<system-reminder>") and text.endswith("</system-reminder>"))):
        text = ""
    print(f"text=<redacted length={len(text)}> kind={kind}", file=sys.stderr)
    return text
