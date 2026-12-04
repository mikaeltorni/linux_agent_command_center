"""Read the poller's verified provider availability for ACC displays."""
import math
import sys
import time

try:
    from rate_limit_timer import read_status
except ModuleNotFoundError:
    from .rate_limit_timer import read_status


POLL_PROVIDER_FOR_HARNESS = {
    "codex": "codex",
    "claude": "claude_code",
    "grok": "grok",
    "openrouter": "openrouter",
    "opencode": "opencode_go",
}


def read_current_harness_status() -> dict | None:
    """Read a current, timestamped poller snapshot.

    Parameters: none.
    Returns: the snapshot, or None when it is unavailable or old.
    """
    print("parameters=none", file=sys.stderr)
    state = read_status()
    try:
        generated = state.get("generated_at")
        interval = state.get("poll_interval_seconds", 5)
        if isinstance(generated, bool) or not isinstance(generated, (int, float)) or not math.isfinite(generated):
            raise ValueError("missing generation time")
        if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not math.isfinite(interval):
            raise ValueError("invalid poll interval")
        age = time.time() - generated
        if age < -30 or age > max(300, min(interval, 3600) * 3):
            raise ValueError("stale poller state")
        providers = state.get("clis")
        if not isinstance(providers, dict):
            raise ValueError("missing provider states")
    except ValueError:
        state = None
    print(object.__repr__(state), file=sys.stderr)
    return state


def available_harnesses():
    """Read current poller availability and map providers to ACC harness kinds.

    Parameters: none.
    Returns: available kinds, or None when the poller state is unavailable or old.
    """
    print("parameters=none", file=sys.stderr)
    state = read_current_harness_status()
    result = None
    if state is not None:
        providers = state["clis"]
        result = {kind for kind, provider in POLL_PROVIDER_FOR_HARNESS.items()
                  if isinstance(providers.get(provider), dict) and providers[provider].get("available") is True}
    print(result, file=sys.stderr)
    return result
