"""Tests for tracker_formatting display helpers."""

from __future__ import annotations

import tracker_formatting as tf


def test_fmt_number_groups_and_falls_back():
    """fmt_number groups thousands and returns '?' on bad input."""
    assert tf.fmt_number(1234567) == "1,234,567"
    assert tf.fmt_number("nope") == "?"


def test_fmt_percent_and_tps():
    """fmt_percent and fmt_tps format numbers and degrade gracefully."""
    assert tf.fmt_percent(42.7) == "43%"
    assert tf.fmt_percent(None) == "?"
    assert tf.fmt_tps(12.34) == "12.3 tok/s"
    assert tf.fmt_tps("x") == "n/a"


def test_usage_accessors():
    """usage_for_kind and lmstudio_stats_for_agent read counters from state."""
    state = {"usage": {"codex": {"a": 1}}, "lmstudio": {"m": {"tokensPerSecond": 5}}}
    assert tf.usage_for_kind(state, "codex") == {"a": 1}
    assert tf.usage_for_kind(state, "missing") == {}
    assert tf.lmstudio_stats_for_agent(state, {"lmstudio_model": "m"}) == {"tokensPerSecond": 5}
    assert tf.lmstudio_stats_for_agent(state, {}) == {}


def test_format_usage_summary():
    """format_usage_summary renders token/context/rate-limit bits."""
    assert tf.format_usage_summary({}) == "usage n/a"
    usage = {
        "last_token_usage": {"total_tokens": 10},
        "total_token_usage": {"total_tokens": 100},
        "model_context_window": 8192,
        "rate_limits": {"primary": {"used_percent": 50}},
    }
    out = tf.format_usage_summary(usage)
    assert "last 10 tok" in out and "total 100 tok" in out and "ctx 8,192" in out and "p 50%" in out


def test_format_lmstudio_summary():
    """format_lmstudio_summary renders throughput and counts."""
    assert tf.format_lmstudio_summary({}) == "LM TPS n/a"
    out = tf.format_lmstudio_summary(
        {"tokensPerSecond": 9.0, "predictedTokensCount": 3, "promptTokensCount": 7, "queued": 2, "status": "ok"}
    )
    assert "9.0 tok/s" in out and "out 3" in out and "in 7" in out and "ok" in out and "q 2" in out


def test_format_duration():
    """format_duration returns 'unknown' on bad input and compact elapsed otherwise."""
    assert tf.format_duration(None) == "unknown"
    assert tf.format_duration("not-a-date") == "unknown"
    assert tf.format_duration("2000-01-01T00:00:00+00:00").endswith(("h 0m", "m 0s")) or "h " in tf.format_duration("2000-01-01T00:00:00+00:00")


def test_console_lines():
    """Render a full monitor snapshot without a Python command handler.
    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    import acc_native

    agents = [{"kind": "qwen", "cwd": "/tmp/test-project", "pid": 42, "lmstudio_model": "local"}]
    state = {"usage": {"qwen": {"model_context_window": 1234, "rate_limits": {
        "secondary": {"used_percent": 12.5}}}}, "lmstudio": {"local": {"tokensPerSecond": 2}}}
    assert acc_native.call(None, "monitor_lines", agents=agents, usage=state["usage"],
                           models=state["lmstudio"], displays={"qwen": "Local", "codex": "Codex Agent"}) == (
        "- Test project (Local, pid 42, unknown) /tmp/test-project\n"
        "  label Agent; command cwd /tmp/test-project\n"
        "  ctx 1,234, s 12%; 2.0 tok/s\n"
    )
    print(None)
