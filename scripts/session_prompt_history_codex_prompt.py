"""scripts/session_prompt_history.py — codex_prompt slice.
"""
from __future__ import annotations


import re
import sys




_CODEX_CONTEXT = re.compile(
    r"(?:# AGENTS\.md instructions for [^\n]+\n+)?"
    r"(?:<INSTRUCTIONS>.*?</INSTRUCTIONS>\s*)?"
    r"(?:<environment_context>.*?</environment_context>\s*)?",
    re.DOTALL,
)


def _is_codex_internal_content(text: str) -> bool:
    """Recognize standalone Codex context records before selecting transcript provenance.

    Parameters: text - extracted user-role record.
    Returns: whether the record consists of generated context.
    """
    print(f"text_length={len(text)}", file=sys.stderr)
    stripped = text.strip()
    result = stripped.startswith("<codex_internal_context") or (
        stripped.endswith(("</INSTRUCTIONS>", "</environment_context>"))
        and _CODEX_CONTEXT.fullmatch(stripped) is not None
    )
    print(result, file=sys.stderr)
    return result
