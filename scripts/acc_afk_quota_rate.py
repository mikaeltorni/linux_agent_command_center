"""Adapt published quota readings to the native dashboard."""
import acc_native


def _quota_reading(window, now, stale=False, active=False):
    """Normalize optional numeric fields before JSON transport.
    Parameters: window - quota publication, now - epoch, stale - outdated flag, active - session activity.
    Returns: numeric sample and display flags.
    """
    print(f"window=<quota> now={now} stale={stale} active={active}")
    result = {
        "now": finite_number(now), "used": finite_number(window.get("used_percent")),
        "reset": finite_number(window.get("resets_at")), "rate": finite_number(window.get("usage_rate")),
        "published": finite_number(window.get("exhaustion_at")),
        "flat": window.get("exhaustion_state") == "flat", "stale": bool(stale), "active": bool(active),
    }
    print(result)
    return result


def retained_deadline(window, now):
    """Project quota exhaustion within one year from the published deadline or last measured rate.

    Parameters: window - published rate-limit window; now - finite epoch seconds.
    Returns: exhaustion epoch later than now within one year, or None when no meaningful rising rate was measured.
    """
    print(f"window=<quota> now={now}")
    result = acc_native.call(None, "quota_deadline", **_quota_reading(window, now))
    print(result)
    return result


def quota_rate_text(window, now, stale, active):
    """Describe a quota window's pace for as long as a session runs on its account.

    Parameters: window - published rate-limit window; now - current epoch seconds; stale - stale account flag; active - whether a session is running on this account.
    Returns: rate detail and display color; the detail is None without a running session, and a measured rate stays visible through late polls.
    """
    print(f"window=<quota> now={now} stale={stale} active={active}")
    result = tuple(acc_native.call(None, "quota_detail", **_quota_reading(window, now, stale, active)))
    print(result)
    return result
