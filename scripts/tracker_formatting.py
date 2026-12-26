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
from datetime import datetime, timezone


def fmt_number(value) -> str:
    """Format a numeric metric for monitor display."""
    try:
        return f"{int(value):,}"
    except Exception:
        return "?"


def fmt_percent(value) -> str:
    """Format a ratio as a percentage."""
    try:
        return f"{float(value):.0f}%"
    except Exception:
        return "?"


def fmt_tps(value) -> str:
    """Format tokens per second for monitor display."""
    try:
        return f"{float(value):.1f} tok/s"
    except Exception:
        return "n/a"


def usage_for_kind(state: dict, kind: str) -> dict:
    """Return aggregate usage counters for an agent kind."""
    return state.get("usage", {}).get(kind, {})


def lmstudio_stats_for_agent(state: dict, agent: dict) -> dict:
    """Return LM Studio metrics associated with an agent."""
    model = agent.get("lmstudio_model") or ""
    if not model:
        return {}
    return state.get("lmstudio", {}).get(model, {})


def format_usage_summary(usage: dict) -> str:
    """Format token usage for the monitor."""
    if not usage:
        return "usage n/a"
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
    return ", ".join(bits) if bits else "usage n/a"


def format_lmstudio_summary(stats: dict) -> str:
    """Format LM Studio throughput for the monitor.
    Parameters: stats - model process and prediction counters.
    Returns: a compact status line.
    """
    print("stats=<redacted model data>", file=sys.stderr)
    if not stats:
        print("LM TPS n/a", file=sys.stderr)
        return "LM TPS n/a"
    parts = [fmt_tps(stats.get("tokensPerSecond"))]
    predicted = stats.get("predictedTokensCount")
    prompt = stats.get("promptTokensCount")
    queued = stats.get("queued")
    status = stats.get("status")
    if predicted is not None:
        parts.append(f"out {fmt_number(predicted)}")
    if prompt is not None:
        parts.append(f"in {fmt_number(prompt)}")
    if status:
        parts.append(str(status))
    if queued not in (None, 0):
        parts.append(f"q {queued}")
    result = ", ".join(parts)
    print("result=<redacted model status>", file=sys.stderr)
    return result


def format_duration(started_at: str | None) -> str:
    """Format elapsed seconds as a compact duration."""
    if not started_at:
        return "unknown"
    try:
        started = datetime.fromisoformat(started_at)
        seconds = max(0, int((datetime.now(timezone.utc) - started).total_seconds()))
    except Exception:
        return "unknown"
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"
