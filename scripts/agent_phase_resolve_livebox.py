"""scripts/agent_phase_resolve.py — livebox slice.
"""
from __future__ import annotations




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
