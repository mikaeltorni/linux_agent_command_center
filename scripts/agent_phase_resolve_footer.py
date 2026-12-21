"""scripts/agent_phase_resolve.py — footer slice.
"""
from __future__ import annotations


import re




def _pane_footer_lines(pane_text: str) -> list[str]:
    """Return the bounded footer above unused trailing tmux screen rows.

    Parameters: pane_text - raw pane capture including blank screen padding.
    Returns: at most fifteen footer lines, excluding Vibe's composer and its chrome.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    lines = (pane_text or "").rstrip().splitlines()
    vibe = _vibe_composer_region(lines)
    if vibe is not None:
        lines = lines[:vibe[0]]
    result = lines[-_TURN_IN_PROGRESS_TAIL_LINES:]
    print(result)
    return result


def _is_turn_completed_line(line: str) -> bool:
    """Return whether one footer line is a Codex or Claude finish marker.

    Parameters: line - one captured terminal line.
    Returns: True when the line reports a finished turn.
    """
    print(f"line={line}")
    result = any(pattern.search(line) for pattern in _TURN_COMPLETED_RES)
    print(result)
    return result


def pane_completed_footer(pane_text: str) -> str:
    """Return the latest final footer text, or empty if a newer spinner wins.

    The marker identifies a completed turn across redraws, so replaying an old
    footer while starting another turn cannot signal a new completion.

    Parameters: pane_text - raw pane capture with its live footer.
    Returns: latest completion marker, or empty text if no current finish exists.
    """
    print(f"pane_text={pane_text}")
    tail = _pane_footer_lines(pane_text)
    for line in reversed(tail):
        if _is_turn_completed_line(line):
            result = line.strip()
            print(result)
            return result
        if any(pattern.search(line.rstrip()) for pattern in _TURN_IN_PROGRESS_RES):
            print("")
            return ""
    print("")
    return ""


def pane_turn_completed(pane_text: str) -> bool:
    """Return whether the latest turn marker is a final footer.

    Parameters: pane_text - raw pane capture with its live footer.
    Returns: True when a Codex or Claude finish marker is the latest one.
    """
    print(f"pane_text={pane_text}")
    result = bool(pane_completed_footer(pane_text))
    print(result)
    return result


def pane_turn_in_progress(pane_text: str) -> bool:
    """Return whether the pane footer shows an in-flight agent turn.

    Parameters: pane_text - live pane capture, footer and blank padding included.
    Returns: ``True`` when a spinner/interrupt-hint line for a running turn is
        visible in the captured footer.
    """
    print(f"pane_text={pane_text}")
    for line in reversed(_pane_footer_lines(pane_text)):
        stripped = line.rstrip()
        if not stripped:
            continue
        if _is_turn_completed_line(stripped):
            print(False)
            return False
        if any(pattern.search(stripped) for pattern in _TURN_IN_PROGRESS_RES):
            print(True)
            return True
    print(False)
    return False


def codex_footer_elapsed_seconds(pane_text: str) -> int | None:
    """Read the live Codex-family footer's elapsed counter, if present.

    Only the same footer shape used by :func:`pane_turn_in_progress` qualifies;
    transcript prose and a finished turn have no run counter to infer from.

    Parameters: pane_text - raw pane capture with its live footer.
    Returns: live Codex footer elapsed seconds, or None without a running marker.
    """
    print(f"pane_text={pane_text}")
    tail = _pane_footer_lines(pane_text)
    for line in reversed(tail):
        if _is_turn_completed_line(line):
            print(None)
            return None
        match = _TURN_IN_PROGRESS_RES[0].search(line.rstrip())
        if match is None:
            continue
        units = re.findall(r"(\d+)\s*([hms])", match.group("elapsed"), re.IGNORECASE)
        if units:
            multipliers = {"h": 3600, "m": 60, "s": 1}
            result = sum(int(value) * multipliers[unit.lower()] for value, unit in units)
            print(result)
            return result
    print(None)
    return None
