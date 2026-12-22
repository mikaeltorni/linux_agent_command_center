"""scripts/session_prompt_history.py — codex_prompt slice.
"""
from __future__ import annotations


import json
import re
import sys




_CODEX_CONTEXT = re.compile(
    r"(?:# AGENTS\.md instructions for [^\n]+\n+)?"
    r"(?:<INSTRUCTIONS>.*?</INSTRUCTIONS>\s*)?"
    r"(?:<environment_context>.*?</environment_context>\s*)?",
    re.DOTALL,
)
_CODEX_GOAL_IMAGES = re.compile(
    r"\n\nReferenced image files:(?:\n- \[Image #\d+\]: /[^\n]+)+\Z"
)
_CODEX_USER_GOAL = re.compile(
    r'<codex_internal_context source="user_goal">\n'
    r'User set the goal: (?P<objective>[^\n]+)\n'
    r'(?:User set goal status: [^\n]+\n)?'
    r'</codex_internal_context>'
)


def _codex_goal_objective(text: str) -> str:
    """Decode a native, provenance-checked Codex goal objective.

    Parameters: text - extracted user.goal record text.
    Returns: the recorded objective including attachment references, or empty.
    """
    print(f"text_length={len(text)}", file=sys.stderr)
    result = ""
    if match := _CODEX_USER_GOAL.fullmatch(text):
        try:
            objective = json.loads(match["objective"])
        except json.JSONDecodeError:
            objective = None
        if isinstance(objective, str):
            result = objective.strip()
    print(f"objective_length={len(result)}", file=sys.stderr)
    return result


def _codex_goal_images(text: str) -> list[str]:
    """Read the attachment paths Codex appends to a goal objective.

    Parameters: text - extracted user.goal record text.
    Returns: referenced image paths in order.
    """
    print(f"text_length={len(text)}", file=sys.stderr)
    match = _CODEX_GOAL_IMAGES.search(_codex_goal_objective(text))
    result = [line.partition("]: ")[2] for line in match[0].splitlines() if line.startswith("- ")] if match else []
    print(f"images={len(result)}", file=sys.stderr)
    return result


def _codex_goal_prompt(text: str) -> str:
    """Show a native Codex goal objective as its authored command.

    Parameters: text - extracted user.goal record text.
    Returns: the authored objective as a /goal prompt, or empty for a non-objective update.
    """
    print(f"text_length={len(text)}", file=sys.stderr)
    prompt = ""
    if objective := _codex_goal_objective(text):
        prompt = f"/goal {_CODEX_GOAL_IMAGES.sub('', objective).rstrip()}"
    print(f"prompt_length={len(prompt)}", file=sys.stderr)
    return prompt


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
