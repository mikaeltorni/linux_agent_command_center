"""scripts/session_prompt_history.py — popup slice.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable




def _popup_turn(turn: str | dict[str, str]) -> str:
    """Format one turn without an ordinal, with user text on the right."""
    if isinstance(turn, str):
        return f"{turn}\n\n"

    def model_effort_label() -> str:
        """Format model settings shared by prompt and completed-work rows."""
        metadata = []
        if model := _metadata_text(turn.get("model")):
            metadata.append(f"Model: {model}")
        if effort := _metadata_text(turn.get("effort")):
            metadata.append(f"Reasoning effort: {effort}")
        return " | ".join(metadata)

    if turn["role"] == "work":
        metadata = model_effort_label()
        suffix = f" | {metadata}" if metadata else ""
        return f"{turn['text']}{suffix}\n\n"
    user = turn["role"] == "user"
    indent = "\t" if user else ""
    content = turn["text"].replace("\n", "\n" + indent)
    if user:
        metadata = model_effort_label()
        if metadata:
            return f"{indent}{metadata}\n{indent}{content}\n\n"
    return f"{indent}{content}\n\n"


def _popup_message_layout(prompts: list[str | dict[str, str]]) -> tuple[str, list[int]]:
    """Build popup text and the character offset at which each turn starts."""
    chunks = [_popup_turn(turn) for turn in prompts]
    if not chunks:
        return "No user prompts were found for this session.\n", []

    starts = []
    offset = 0
    for chunk in chunks:
        starts.append(offset)
        offset += len(chunk)
    return "".join(chunks).rstrip() + "\n", starts


def _handle_history_navigation(
    key_name: str | None,
    control_down: bool,
    cursor_offset: int,
    message_starts: list[int],
    move_cursor: Callable[[int], None],
) -> bool:
    """Move to the adjacent turn for Ctrl+Up/Down, consuming both keys."""
    if not control_down or key_name not in {"Up", "Down"}:
        return False

    current_index = max(
        (index for index, offset in enumerate(message_starts) if offset <= cursor_offset),
        default=None,
    )
    if current_index is not None:
        target_index = current_index - 1 if key_name == "Up" else current_index + 1
        if 0 <= target_index < len(message_starts):
            move_cursor(message_starts[target_index])
    return True


def _popup_response_status(response: int, close_responses: Iterable[int]) -> int:
    """Treat dialog close and Escape responses as a successful dismissal."""
    return 0 if response in close_responses else int(response)


def _history_navigation_labels(
    total_lines: int,
    first_visible_line: int,
    last_visible_line: int,
) -> tuple[str, str]:
    """Describe logical transcript lines outside the visible text range."""
    total_lines = max(0, total_lines)
    if total_lines == 0:
        return "… 0 lines available above", "… 0 lines below"

    first_visible_line = min(max(0, first_visible_line), total_lines - 1)
    last_visible_line = min(
        max(first_visible_line, last_visible_line),
        total_lines - 1,
    )
    lines_above = first_visible_line
    lines_below = total_lines - last_visible_line - 1
    above_unit = "line" if lines_above == 1 else "lines"
    below_unit = "line" if lines_below == 1 else "lines"
    return (
        f"… {lines_above} {above_unit} available above",
        f"… {lines_below} {below_unit} below",
    )


def _update_prompt_history_navigation(
    text_view,
    adjustment,
    above_label,
    below_label,
) -> None:
    """Refresh sticky line counts from the text view's current scroll range."""
    buffer = text_view.get_buffer()
    total_lines = buffer.get_line_count()
    if total_lines <= 0:
        above_label.set_text("… 0 lines available above")
        below_label.set_text("… 0 lines below")
        return

    scroll_top = max(0, int(adjustment.get_value()))
    scroll_bottom = max(
        scroll_top,
        int(adjustment.get_value() + adjustment.get_page_size()) - 1,
    )
    first_iter, _ = text_view.get_line_at_y(scroll_top)
    last_iter, _ = text_view.get_line_at_y(scroll_bottom)
    above_text, below_text = _history_navigation_labels(
        total_lines,
        first_iter.get_line(),
        last_iter.get_line(),
    )
    above_label.set_text(above_text)
    below_label.set_text(below_text)
