"""scripts/acc_rate_limit_windows.py — rate_limited slice.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any, Callable, Iterable, Mapping, Sequence
from rate_limit_timer import RateLimitTimer, read_status, timer_for_kind




def rate_limited_windows(
    windows: Sequence[AgentWindow],
    *,
    status: Mapping[str, Any] | None = None,
    now: float | None = None,
) -> list[tuple[AgentWindow, RateLimitTimer]]:
    """Pair each blocked agent window with the limit that stopped it.

    Args:
        windows: Candidate terminals from :func:`discover_agent_windows`.
        status: Optional pre-read poller document (tests / one read per call).
        now: Optional epoch seconds override.

    Returns:
        ``(window, timer)`` for every terminal whose harness is out of budget.
        Terminals with budget left, and kinds with no rate-limit surface, are
        absent.
    """
    document = status if status is not None else read_status()
    if not document:
        return []
    moment = time.time() if now is None else float(now)
    # One poller lookup per account, not per window: several terminals commonly
    # share a login.
    by_account: dict[tuple[str, str], RateLimitTimer | None] = {}
    blocked: list[tuple[AgentWindow, RateLimitTimer]] = []
    for window in windows:
        key = (window.kind, window.codex_instance)
        if key not in by_account:
            by_account[key] = timer_for_kind(
                window.kind,
                instance=window.codex_instance,
                status=document,
                now=moment,
            )
        timer = by_account[key]
        if timer is not None and timer.exhausted:
            blocked.append((window, timer))
    return blocked


def _minimize_window(
    window_id: str,
    *,
    xdotool: str,
    run: Callable[..., subprocess.CompletedProcess[str]],
) -> bool:
    """Minimize one X11 window, returning whether ``xdotool`` accepted it."""
    try:
        result = run(
            [xdotool, "windowminimize", window_id],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("window minimize failed window=%s: %s", window_id, exc)
        return False
    if result.returncode != 0:
        logger.warning(
            "window minimize rejected window=%s status=%s",
            window_id,
            result.returncode,
        )
        return False
    return True
