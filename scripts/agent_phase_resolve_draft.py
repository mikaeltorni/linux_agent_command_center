"""scripts/agent_phase_resolve.py — draft slice.
"""
from __future__ import annotations


import re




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
