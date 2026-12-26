"""Facts that the native library reads from an agent's captured terminal screen."""

from __future__ import annotations

import sys
from functools import lru_cache
from typing import Any

import acc_native
from acc_logging_utils import get_logger

logger = get_logger(__name__)


@lru_cache(maxsize=256)
def _facts(pane_text: str) -> dict[str, Any]:
    """Read every fact of one capture once, however many callers ask.

    Parameters: pane_text - plain terminal capture.
    Returns: the facts by name; callers must not change them.
    """
    print(f"pane_text=<{len(pane_text)} characters>", file=sys.stderr)
    # A lone surrogate from a damaged character has no JSON form in Rust.
    clean = pane_text.encode("utf-8", "replace").decode("utf-8")
    result = acc_native.call(logger, "pane_facts", text=clean)
    print(f"facts={len(result)}", file=sys.stderr)
    return result


def _fact(pane_text: str | None, name: str) -> Any:
    """Read one fact of a capture.

    Parameters: pane_text - plain capture, or None for an empty one; name - fact name.
    Returns: the fact's value.
    """
    print(f"pane_text=<redacted> name={name}", file=sys.stderr)
    result = _facts(pane_text or "")[name]
    print("<redacted>" if isinstance(result, str) else result, file=sys.stderr)
    return result


def pane_turn_in_progress(pane_text: str) -> bool:
    """Tell whether the footer shows a running turn.

    Parameters: pane_text - plain capture, blank padding included.
    Returns: True for a spinner or interrupt hint newer than any finish marker.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "in_progress")
    print(result, file=sys.stderr)
    return result


def pane_completed_footer(pane_text: str) -> str:
    """Read the finish marker when it is the latest turn marker.

    The marker identifies a finished turn across redraws, so an old footer
    above a new turn cannot signal a new finish.

    Parameters: pane_text - plain capture.
    Returns: the marker, or empty text.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "completed")
    print("<redacted>", file=sys.stderr)
    return result


def pane_turn_completed(pane_text: str) -> bool:
    """Tell whether the latest turn marker is a finish.

    Parameters: pane_text - plain capture.
    Returns: True for a Codex or Claude finish marker.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = bool(_fact(pane_text, "completed"))
    print(result, file=sys.stderr)
    return result


def pane_awaits_background_agents(pane_text: str) -> bool:
    """Tell whether Claude's latest turn marker is its wait for agents.

    Parameters: pane_text - plain capture.
    Returns: True while Claude waits for agents it started.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "background")
    print(result, file=sys.stderr)
    return result


def codex_footer_elapsed_seconds(pane_text: str) -> int | None:
    """Read the clock of a running Codex turn.

    Parameters: pane_text - plain capture.
    Returns: its seconds, or None without a running turn.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "elapsed")
    print(result, file=sys.stderr)
    return result


def codex_footer_reasoning_effort(pane_text: str) -> str:
    """Read the effort in the Codex status row below its composer.

    Parameters: pane_text - plain capture.
    Returns: the lowercase effort, or empty text without such a row.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "effort")
    print(result, file=sys.stderr)
    return result


def pane_has_active_goal(pane_text: str) -> bool:
    """Tell whether the pane shows an active ``/goal``.

    Parameters: pane_text - plain capture.
    Returns: True while the session pursues a goal.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "goal")
    print(result, file=sys.stderr)
    return result


def live_text_box_draft_text(pane_text: str) -> str:
    """Read the text typed into the live text box.

    Parameters: pane_text - plain capture.
    Returns: the typed text, or empty text for an empty box or its hint.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "draft")
    print("<redacted>", file=sys.stderr)
    return result


def live_text_box_has_draft(pane_text: str) -> bool:
    """Tell whether the live text box holds typed text.

    Parameters: pane_text - plain capture.
    Returns: True for typed text.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = bool(_fact(pane_text, "draft"))
    print(result, file=sys.stderr)
    return result


def live_text_box_present(pane_text: str) -> bool:
    """Tell whether the live text box is visible.

    Parameters: pane_text - plain capture.
    Returns: True when the capture contains it.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "composer")
    print(result, file=sys.stderr)
    return result


def pane_in_history(pane_text: str) -> bool:
    """Tell whether the pane shows a scrolled-up history indicator.

    Parameters: pane_text - plain capture.
    Returns: True when the interface displays a scroll-to-bottom or latest-jump control.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "history")
    print(result, file=sys.stderr)
    return result


def strip_live_text_box_draft(pane_text: str) -> str:
    """Replace the live text box with a bare prompt.

    Typing then leaves an activity fingerprint of the pane unchanged, so it
    does not look like agent work.

    Parameters: pane_text - plain capture.
    Returns: the capture without typed text.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "residual")
    print("<redacted>", file=sys.stderr)
    return result


def pane_screen(pane_text: str) -> dict[str, Any] | None:
    """Select what the phase decision needs from a capture.

    Parameters: pane_text - plain capture.
    Returns: the facts, or None for an empty capture.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    names = ("in_progress", "completed", "background", "draft", "composer", "history", "interrupted", "stopped")
    facts = _facts(pane_text) if pane_text else None
    result = {name: facts[name] for name in names} if facts else None
    print(f"facts={len(result or {})}", file=sys.stderr)
    return result


def interrupted_pane_message(pane_text: str) -> str | None:
    """Read the interrupted banner when it is the last row above the text box.

    Parameters: pane_text - plain capture.
    Returns: the banner, or None when it is absent or older than other output.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "interrupted")
    print(result, file=sys.stderr)
    return result


def stale_pane_message(pane_text: str) -> str | None:
    """Read the first banner that stops a run.

    Parameters: pane_text - plain capture.
    Returns: the banner, or None.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "stopped")
    print(result, file=sys.stderr)
    return result


def pane_model_at_capacity(pane_text: str) -> bool:
    """Tell whether the latest banner reports a model at capacity.

    Parameters: pane_text - plain capture.
    Returns: True for the capacity banner.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "capacity")
    print(result, file=sys.stderr)
    return result


def pane_questions(pane_text: str) -> dict[str, bool]:
    """Find questions that wait for the user.

    Parameters: pane_text - plain capture.
    Returns: whether each CLI's question controls show, by CLI name.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "questions")
    print(result, file=sys.stderr)
    return result


def pane_provider_error(pane_text: str) -> str | None:
    """Read the latest error row of the provider.

    Parameters: pane_text - plain capture.
    Returns: the row, or None.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "error")
    print("<redacted>", file=sys.stderr)
    return result


def pane_restart(pane_text: str) -> dict[str, Any] | None:
    """Read the clock time at which Claude continues by itself.

    Parameters: pane_text - plain capture.
    Returns: hour, minute and zone name, or None.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "restart")
    print(result, file=sys.stderr)
    return result


def codex_resume_seconds(pane_text: str) -> int | None:
    """Read the time until Codex retries by itself.

    Parameters: pane_text - plain capture.
    Returns: the seconds, or None without a live countdown.
    """
    print("pane_text=<redacted>", file=sys.stderr)
    result = _fact(pane_text, "resume")
    print(result, file=sys.stderr)
    return result


def plain_text_without_suggestion(styled: str) -> str:
    """Remove styling, and the faint suggestion in the bottom text box.

    Parameters: styled - output of ``tmux capture-pane -e``.
    Returns: plain pane text; faint text outside the text box is kept.
    """
    print(f"styled=<pane redacted, {len(styled)} characters>", file=sys.stderr)
    clean = styled.encode("utf-8", "replace").decode("utf-8")
    result = acc_native.call(logger, "pane_plain", styled=clean)
    print(f"<pane redacted, {len(result)} characters>", file=sys.stderr)
    return result
