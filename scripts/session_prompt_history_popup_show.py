"""scripts/session_prompt_history.py — popup_show slice.
"""
from __future__ import annotations

from tracker_sessions import BOOT_CONTINUATION_PROMPT, ensure_gui_session_env




def show_prompt_history_popup(title: str, prompts: list[str | dict[str, str]]) -> int:
    """Show live line counts and Ctrl+Up/Down conversation navigation."""
    ensure_gui_session_env()
    body, message_starts = _popup_message_layout(prompts)
    try:
        status = _run_history_popup(title, body, message_starts, _popup_image_offsets(prompts, message_starts))
    except Exception as exc:
        logger.error("prompt history popup failed: %s", exc)
        return 2
    logger.info("prompt history popup closed status=%s", status)
    return status
