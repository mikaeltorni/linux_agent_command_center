"""acc_afk_indicator.py — continuous quota rate and projected-limit text for running sessions.
"""


MAX_PROJECTED_LIMIT_SECONDS = 365 * 86400


def is_over_horizon_rate(window, now):
    """Check whether a window's depletion projection exceeds the one-year display horizon.

    Parameters: window - published rate-limit window; now - finite epoch seconds or None.
    Returns: True when the published deadline or measured rate implies depletion beyond one year.
    """
    print(f"window={window} now={now}")
    exhaustion = finite_number(window.get("exhaustion_at"))
    over_deadline = exhaustion is not None and now is not None and exhaustion - now > MAX_PROJECTED_LIMIT_SECONDS
    rate = finite_number(window.get("usage_rate"))
    used = finite_number(window.get("used_percent"))
    over_rate = (
        rate is not None and rate > 0 and used is not None and used < 100
        and (100 - used) / rate > MAX_PROJECTED_LIMIT_SECONDS
    )
    result = over_deadline or over_rate
    print(result)
    return result


def retained_deadline(window, now):
    """Project quota exhaustion within one year from the published deadline or last measured rate.

    Parameters: window - published rate-limit window; now - finite epoch seconds.
    Returns: exhaustion epoch later than now within one year, or None when no meaningful rising rate was measured.
    """
    print(f"window={window} now={now}")
    result = finite_number(window.get("exhaustion_at"))
    if result is None or result <= now:
        # The poller is late or between readings; carry its last measured pace forward.
        rate = finite_number(window.get("usage_rate"))
        used = finite_number(window.get("used_percent"))
        measured = rate is not None and rate > 0 and used is not None and used < 100
        result = now + (100 - used) / rate if measured else None
    if result is not None and result - now > MAX_PROJECTED_LIMIT_SECONDS:
        result = None
    print(result)
    return result


def projected_limit_text(deadline, reset, now):
    """Format a projected exhaustion time beside its distance from the quota reset.

    Parameters: deadline - projected exhaustion epoch; reset - finite reset epoch or None; now - current epoch seconds.
    Returns: detail text and display color, with None text when the deadline is not a displayable time.
    """
    print(f"deadline={deadline} reset={reset} now={now}")
    when = local_timestamp(deadline)
    color = "#b6c8d8"
    text = None
    if when is not None:
        difference = ""
        if reset is not None:
            delta = deadline - reset
            direction = "before" if delta < 0 else "after" if delta > 0 else "at"
            difference = f" · {format_usage_duration(abs(delta))} {direction} reset"
            color = "#ff7185" if delta < 0 else "#42e68b"
        text = f"Projected limit {when}  ·  {format_usage_duration(deadline - now)}{difference}"
    result = (text, color)
    print(result)
    return result


def quota_rate_text(window, now, stale, active):
    """Describe a quota window's pace for as long as a session runs on its account.

    Parameters: window - published rate-limit window; now - current epoch seconds; stale - stale account flag; active - whether a session is running on this account.
    Returns: rate detail and display color; the detail is None without a running session, and a measured rate stays visible through late polls.
    """
    print(f"window={window} now={now} stale={stale} active={active}")
    result = (None, "#b6c8d8")
    if active:
        reference = finite_number(now)
        deadline = retained_deadline(window, reference) if reference is not None else None
        if deadline is not None:
            result = projected_limit_text(deadline, finite_number(window.get("resets_at")), reference)
        if result[0] is None:
            if (
                window.get("exhaustion_state") == "flat"
                or finite_number(window.get("usage_rate")) == 0
                or is_over_horizon_rate(window, reference)
            ):
                rate = "0%/h · no depletion"
            else:
                rate = "unavailable" if stale else "estimating"
            result = (f"Observed rate · {rate}", "#b6c8d8")
    print(result)
    return result
