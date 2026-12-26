"""Compatibility bindings for Rust monitor metrics."""

import sys
import acc_native


def fmt_number(value) -> str:
    """Format a numeric metric for monitor display.
    Parameters: value - numeric metric.
    Returns: formatted monitor text.
    """
    print(f"value={value}", file=sys.stderr)
    result = acc_native.call(None, "monitor_metric", metric="count", value=value)
    print(result, file=sys.stderr)
    return result


def fmt_percent(value) -> str:
    """Format a ratio as a percentage.
    Parameters: value - numeric metric.
    Returns: formatted monitor text.
    """
    print(f"value={value}", file=sys.stderr)
    result = acc_native.call(None, "monitor_metric", metric="percent", value=value)
    print(result, file=sys.stderr)
    return result


def fmt_tps(value) -> str:
    """Format tokens per second for monitor display.
    Parameters: value - numeric metric.
    Returns: formatted monitor text.
    """
    print(f"value={value}", file=sys.stderr)
    result = acc_native.call(None, "monitor_metric", metric="tps", value=value)
    print(result, file=sys.stderr)
    return result


def usage_for_kind(state: dict, kind: str) -> dict:
    """Return aggregate usage counters for an agent kind.
    Parameters: state - tracker snapshot; kind - agent type.
    Returns: counter mapping.
    """
    print(f"state=<redacted> kind={kind}", file=sys.stderr)
    result = acc_native.call(None, "monitor_metric", metric="kind", usage=state.get("usage", {}), kind=kind)
    print("result=<redacted counters>", file=sys.stderr)
    return result


def lmstudio_stats_for_agent(state: dict, agent: dict) -> dict:
    """Return LM Studio metrics associated with an agent.
    Parameters: state - tracker snapshot; agent - session row.
    Returns: counter mapping.
    """
    print(f"state=<redacted> agent=<redacted>", file=sys.stderr)
    result = acc_native.call(None, "monitor_metric", metric="model", models=state.get("lmstudio", {}), agent=agent)
    print("result=<redacted counters>", file=sys.stderr)
    return result


def format_usage_summary(usage: dict) -> str:
    """Format token usage for the monitor.
    Parameters: usage - token counters.
    Returns: formatted monitor text.
    """
    print(f"usage=<redacted>", file=sys.stderr)
    result = acc_native.call(None, "monitor_metric", metric="usage", usage=usage)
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
    result = acc_native.call(None, "monitor_metric", metric="duration", started_at=started_at)
    print(result, file=sys.stderr)
    return result
