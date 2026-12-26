"""acc_afk_indicator.py - 24h presence line from the native library."""

import sys

import acc_native
from acc_logging_utils import get_logger

presence_logger = get_logger("acc_afk_presence")


def format_activity_tokens(count):
    """Shorten a token count.

    Parameters: count - tokens.
    Returns: text such as 123K, 5.5M or 1.25B.
    """
    print(f"count={count}", file=sys.stderr)
    result = acc_native.call(presence_logger, "compact_tokens", count=count)
    print(result, file=sys.stderr)
    return result


def activity_presence_line(state, status, bar, activity, now):
    """Sum up the last 24 hours of all agents.

    Parameters: state - state folder; status - agent snapshot; bar - model status; activity - daily activity; now - Unix time.
    Returns: the line, or None when nothing is known.
    """
    print(f"state={state} status=<redacted> bar=<redacted> activity=<redacted> now={now}", file=sys.stderr)
    result = acc_native.call(
        presence_logger, "presence_line", state=str(state), status=status, bar=bar, activity=activity, now=now
    )
    print(result, file=sys.stderr)
    return result
