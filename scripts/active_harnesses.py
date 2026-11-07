"""Read the poller's verified provider availability for ACC displays."""
import json
import math
import os
import sys
import time
from pathlib import Path


POLL_PROVIDER_FOR_HARNESS = {
    "codex": "codex",
    "claude": "claude_code",
    "grok": "grok",
    "openrouter": "openrouter",
    "opencode": "opencode_go",
}


def available_harnesses():
    """Read current poller availability and map providers to ACC harness kinds.

    Parameters: none.
    Returns: available kinds, or None when the poller state is unavailable or old.
    """
    print("parameters=none", file=sys.stderr)
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    try:
        state = json.loads((state_home / "agentic-cli-status" / "status.json").read_text(encoding="utf-8"))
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
        result = {kind for kind, provider in POLL_PROVIDER_FOR_HARNESS.items()
                  if isinstance(providers.get(provider), dict) and providers[provider].get("available") is True}
    except (OSError, ValueError, TypeError, AttributeError):
        result = None
    print(result, file=sys.stderr)
    return result
