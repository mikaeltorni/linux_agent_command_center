"""Focused sibling module of kitty_outline.py (kitty_outline_xrandr).
"""
from __future__ import annotations

import re




def parse_xrandr_max_refresh_hz(xrandr_text: str) -> float:
    """Parse ``xrandr`` output for the highest starred (active) refresh rate.

    Args:
        xrandr_text: Full or partial ``xrandr --current`` text.

    Returns:
        Max Hz among modes marked with ``*``, or 60.0 when none found.
    """
    import re

    rates: list[float] = []
    # e.g. "3840x2160    119.98*+" or "59.98*"
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*\*", xrandr_text or ""):
        try:
            rates.append(float(match.group(1)))
        except ValueError:
            continue
    return max(rates) if rates else 60.0
