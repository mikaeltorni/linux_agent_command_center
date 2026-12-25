"""scripts/agent_phase_resolve.py — footer slice.
"""
from __future__ import annotations


import re
from functools import lru_cache




def _without_claude_agent_list(lines: list[str]) -> list[str]:
    """Drop Claude's trailing agent list, which grows with every running agent.

    Parameters: lines - pane rows without trailing blank padding.
    Returns: rows above the list, or the same rows when no list ends the pane.
    """
    print(f"lines={object.__repr__(lines)}")
    result = lines
    for index in range(len(lines) - 1, -1, -1):
        if _CLAUDE_AGENT_LIST_MAIN_RE.match(lines[index]):
            result = lines[:index]
            break
        if not _CLAUDE_AGENT_LIST_ROW_RE.match(lines[index]):
            break
    print(object.__repr__(result))
    return result


def _pane_footer_lines(pane_text: str) -> list[str]:
    """Return the bounded footer above unused trailing tmux screen rows.

    Parameters: pane_text - raw pane capture including blank screen padding.
    Returns: at most fifteen footer lines, excluding Vibe's composer and its chrome
        and Claude's agent list.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    lines = _without_claude_agent_list((pane_text or "").rstrip().splitlines())
    vibe = _vibe_composer_region(lines)
    if vibe is not None:
        lines = lines[:vibe[0]]
    result = lines[-_TURN_IN_PROGRESS_TAIL_LINES:]
    print(result)
    return result


@lru_cache(maxsize=8192)
@lru_cache(maxsize=8192)
def _is_turn_completed_line(line: str) -> bool:
    """Return whether one footer line is a Codex or Claude finish marker.

    Parameters: line - one captured terminal line.
    Returns: True when the line reports a finished turn.
    """
    print(f"line={line}")
    result = any(pattern.search(line) for pattern in _TURN_COMPLETED_RES)
    print(result)
    return result


def _claude_mode_line_busy(pane_text: str) -> bool:
    """Return whether Claude's mode line below the composer offers the interrupt key.

    Parameters: pane_text - raw pane capture.
    Returns: True while Claude works; transcript and draft copies do not count.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    text = pane_text or ""
    rules = list(_INPUT_BOX_RULE_RE.finditer(text))
    composer = text[rules[-2].end():rules[-1].start()] if len(rules) > 1 else ""
    result = composer.lstrip().startswith("❯") and bool(
        _CLAUDE_BUSY_MODE_RE.search(text[rules[-1].end():])
    )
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
    if _claude_mode_line_busy(pane_text):
        print("")
        return ""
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
    if _claude_mode_line_busy(pane_text):
        print(True)
        return True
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


def pane_awaits_background_agents(pane_text: str) -> bool:
    """Return whether Claude's latest turn marker is its background-agent wait.

    Parameters: pane_text - raw pane capture with its live footer.
    Returns: True while Claude waits for agents it started.
    """
    print(f"pane_text={object.__repr__(pane_text)}")
    result = False
    for line in reversed(_pane_footer_lines(pane_text)):
        if _CLAUDE_BACKGROUND_WAIT_RE.search(line):
            result = True
            break
        if _is_turn_completed_line(line) or any(
            pattern.search(line.rstrip()) for pattern in _TURN_IN_PROGRESS_RES
        ):
            break
    print(result)
    return result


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
