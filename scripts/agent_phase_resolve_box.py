"""scripts/agent_phase_resolve.py — box slice.
"""
from __future__ import annotations


import re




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
