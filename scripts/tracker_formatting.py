#!/usr/bin/env python3
"""
tracker_formatting.py — Display/formatting helpers for the agent tracker monitor.

Pure presentation helpers (no tracker state mutation): numeric/percent/throughput
formatting, token-usage and LM Studio summaries, elapsed-duration formatting, and
small state accessors used to build those summaries.

Components:
  - fmt_number / fmt_percent / fmt_tps: format single numeric metrics.
  - usage_for_kind / lmstudio_stats_for_agent: read counters out of the state dict.
  - format_usage_summary / format_lmstudio_summary: one-line metric summaries.
  - format_duration: compact elapsed time from an ISO start timestamp.
"""

import sys
import acc_native
from datetime import datetime, timezone


def fmt_number(value) -> str:
    """Format a numeric metric for monitor display.
    Parameters: value - numeric metric.
    Returns: formatted monitor text.
    """
    print(f"value={value}", file=sys.stderr)
    try:
        result = f"{int(value):,}"
        print(result, file=sys.stderr)
        return result
    except Exception:
        result = "?"
        print(result, file=sys.stderr)
        return result


def fmt_percent(value) -> str:
    """Format a ratio as a percentage.
    Parameters: value - numeric metric.
    Returns: formatted monitor text.
    """
    print(f"value={value}", file=sys.stderr)
    try:
        result = f"{float(value):.0f}%"
        print(result, file=sys.stderr)
        return result
    except Exception:
        result = "?"
        print(result, file=sys.stderr)
        return result


def fmt_tps(value) -> str:
    """Format tokens per second for monitor display.
    Parameters: value - numeric metric.
    Returns: formatted monitor text.
    """
    print(f"value={value}", file=sys.stderr)
    try:
        result = f"{float(value):.1f} tok/s"
        print(result, file=sys.stderr)
        return result
    except Exception:
        result = "n/a"
        print(result, file=sys.stderr)
        return result


def usage_for_kind(state: dict, kind: str) -> dict:
    """Return aggregate usage counters for an agent kind.
    Parameters: state - tracker snapshot; kind - agent type.
    Returns: counter mapping.
    """
    print(f"state=<redacted> kind={kind}", file=sys.stderr)
    result = state.get("usage", {}).get(kind, {})
    print("result=<redacted counters>", file=sys.stderr)
    return result


def lmstudio_stats_for_agent(state: dict, agent: dict) -> dict:
    """Return LM Studio metrics associated with an agent.
    Parameters: state - tracker snapshot; agent - session row.
    Returns: counter mapping.
    """
    print(f"state=<redacted> agent=<redacted>", file=sys.stderr)
    model = agent.get("lmstudio_model") or ""
    if not model:
        result = {}
        print("result=<redacted counters>", file=sys.stderr)
        return result
    result = state.get("lmstudio", {}).get(model, {})
    print("result=<redacted counters>", file=sys.stderr)
    return result


def format_usage_summary(usage: dict) -> str:
    """Format token usage for the monitor.
    Parameters: usage - token counters.
    Returns: formatted monitor text.
    """
    print(f"usage=<redacted>", file=sys.stderr)
    if not usage:
        result = "usage n/a"
        print(result, file=sys.stderr)
        return result
    total = usage.get("total_token_usage", {}).get("total_tokens")
    last = usage.get("last_token_usage", {}).get("total_tokens")
    context = usage.get("model_context_window")
    bits = []
    if last is not None:
        bits.append(f"last {fmt_number(last)} tok")
    if total is not None:
        bits.append(f"total {fmt_number(total)} tok")
    if context is not None:
        bits.append(f"ctx {fmt_number(context)}")
    for key in ("primary", "secondary"):
        limit = usage.get("rate_limits", {}).get(key)
        if isinstance(limit, dict) and limit.get("used_percent") is not None:
            bits.append(f"{key[:1]} {fmt_percent(limit.get('used_percent'))}")
    result = ", ".join(bits) if bits else "usage n/a"
    print(result, file=sys.stderr)
    return result


def format_lmstudio_summary(stats: dict) -> str:
    """Format LM Studio throughput for the monitor.
    Parameters: stats - model process and prediction counters.
    Returns: a compact status line.
    """
    print("stats=<redacted model data>", file=sys.stderr)
    result = acc_native.call(None, "lm_summary", stats=stats)
    print("result=<redacted model status>", file=sys.stderr)
    return result


def format_duration(started_at: str | None) -> str:
    """Format elapsed seconds as a compact duration.
    Parameters: started_at - ISO start timestamp.
    Returns: formatted monitor text.
    """
    print(f"started_at={started_at}", file=sys.stderr)
    if not started_at:
        result = "unknown"
        print(result, file=sys.stderr)
        return result
    try:
        started = datetime.fromisoformat(started_at)
        seconds = max(0, int((datetime.now(timezone.utc) - started).total_seconds()))
    except Exception:
        result = "unknown"
        print(result, file=sys.stderr)
        return result
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        result = f"{hours}h {minutes}m"
        print(result, file=sys.stderr)
        return result
    if minutes:
        result = f"{minutes}m {seconds}s"
        print(result, file=sys.stderr)
        return result
    result = f"{seconds}s"
    print(result, file=sys.stderr)
    return result
