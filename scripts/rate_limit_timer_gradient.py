"""scripts/rate_limit_timer.py — gradient slice.
"""
from __future__ import annotations




def _lerp_channel(start: int, end: int, ratio: float) -> int:
    """Interpolate one 8-bit color channel."""
    return max(0, min(255, int(round(start + (end - start) * ratio))))


def gradient_rgb(left: int) -> tuple[int, int, int]:
    """Return the bar's gradient color for a percent-left value.

    100 left is green, ~50 is yellow, 1 is orange, and 0 snaps to red — the
    same two-segment interpolation through a yellow midpoint the taskbar
    extension performs, so both surfaces color a budget identically.

    Args:
        left: Remaining budget as a whole percent (0-100).

    Returns:
        RGB triple.
    """
    value = max(0, min(100, int(left)))
    if value <= 0:
        return EMPTY_RGB
    if value >= 50:
        ratio = (100 - value) / 50.0
        start, end = GRADIENT_FULL_RGB, GRADIENT_MID_RGB
    else:
        ratio = (50 - value) / 49.0
        start, end = GRADIENT_MID_RGB, GRADIENT_LOW_RGB
    return (
        _lerp_channel(start[0], end[0], ratio),
        _lerp_channel(start[1], end[1], ratio),
        _lerp_channel(start[2], end[2], ratio),
    )


def format_countdown(seconds: float) -> str:
    """Format remaining seconds as a compact, live-reading countdown.

    Resolution tightens as the reset approaches so a nearly-free terminal
    visibly ticks: days/hours far out, ``4h59m`` within a day, ``55m`` above
    ten minutes, then ``9m12s`` and ``42s``.

    Args:
        seconds: Seconds until the reset (negative treated as zero).

    Returns:
        Human-readable countdown such as ``2d 3h``, ``4h59m``, or ``42s``.
    """
    total = max(0, int(seconds))
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes >= 10:
        return f"{minutes}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


def timer_prefix(label: str, exhausted: bool) -> str:
    """Return the static banner text rendered before the countdown.

    Args:
        label: Poller window label.
        exhausted: True when the window has no budget left.

    Returns:
        Prefix such as ``5h reset`` or ``reset``. Exhausted windows use only
        the reset label because the red color and live countdown identify the
        blocked state.
    """
    tag = WINDOW_TAGS.get(label, label or "limit")
    return "reset" if exhausted else f"{tag} reset"
