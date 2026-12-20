"""scripts/rate_limit_timer.py — floor slice.
"""
from __future__ import annotations


import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Mapping




CODEX_WEEKLY_FLOOR_ENV = "ACC_CODEX_WEEKLY_FLOOR_PERCENT"
CODEX_WEEKLY_FLOOR_INSTANCES_ENV = "ACC_CODEX_WEEKLY_FLOOR_INSTANCES"
CODEX_WEEKLY_FLOOR_KEY = "codex_weekly_floor_percent"


def require_weekly_floor(percent: float) -> float:
    """Validate a converted weekly remaining percentage.

    Parameters: percent - floor requested by the operator.
    Returns: the accepted floor, where zero disables the policy.
    """
    print(f"percent={percent}", file=sys.stderr)
    if not 0 <= percent <= 100:
        raise ValueError("Weekly floor must be between 0 and 100 percent.")
    print(percent, file=sys.stderr)
    return percent


def codex_weekly_floor(state_dir: Path | None = None) -> tuple[float, frozenset[int]]:
    """Read the effective threshold and participating Codex account IDs.

    Parameters: state_dir - optional explicit tracker state directory.
    Returns: the configured floor and participating IDs; zero means disabled.
    """
    print(f"state_dir={state_dir}", file=sys.stderr)
    root = state_dir or Path(
        os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR")
        or os.environ.get("AGENT_COMMAND_CENTER_STATE_DIR")
        or Path.home() / ".local/state/codex-agent-tracker"
    )
    try:
        settings = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    saved = settings.get(CODEX_WEEKLY_FLOOR_KEY, 0) if isinstance(settings, dict) else 0
    try:
        percent = require_weekly_floor(float(os.environ.get(CODEX_WEEKLY_FLOOR_ENV, saved)))
    except (TypeError, ValueError):
        percent = 0.0
    selector = os.environ.get(CODEX_WEEKLY_FLOOR_INSTANCES_ENV, "2,3")
    instances = frozenset(int(part) for part in selector.split(",")
                          if re.fullmatch(r"[1-9]", part.strip()))
    result = percent, instances
    print(result, file=sys.stderr)
    return result


def reset_passed(window: Mapping[str, Any], now: float) -> bool:
    """Return True when a window's reset moment is in the past.

    Mirrors the taskbar extension: a rolled-over window has replenished even
    when the newest reading still records the pre-reset exhaustion.

    Args:
        window: One poller window entry.
        now: Current epoch seconds.

    Returns:
        True when ``resets_at`` exists and is no longer in the future.
    """
    resets_at = window.get("resets_at")
    try:
        return resets_at is not None and float(resets_at) <= now
    except (TypeError, ValueError):
        return False


def percent_left(window: Mapping[str, Any], now: float) -> int:
    """Round remaining quota while reserving zero for exhaustion.

    Parameters: window - provider usage reading; now - reference epoch seconds.
    Returns: whole percentage left, or 100 after reset or for missing data.
    """
    print(f"window={object.__repr__(window)} now={now}")
    if reset_passed(window, now):
        print(100)
        return 100
    try:
        used = float(window.get("used_percent"))
    except (TypeError, ValueError):
        print(100)
        return 100
    if not math.isfinite(used) or not 0 <= used <= 100:
        print(100)
        return 100
    result = 0 if used == 100 else max(1, round(100.0 - used))
    print(result)
    return result
