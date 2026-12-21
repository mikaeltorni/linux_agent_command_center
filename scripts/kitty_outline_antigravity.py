"""Refresh a terminal clock between full ACC status publications."""

from dataclasses import replace
from functools import lru_cache
import os
from pathlib import Path

from agent_activity_age import ACTIVITY_AGE_RGB, RUN_TIMER_RGB, parse_activity_epoch
from antigravity_status import ACTIVE, launch_status_path, read_launch_status


@lru_cache(maxsize=64)
def _clock_sample(root, token, revision):
    """Reuse the native clock until the bridge atomically replaces its launch file.

    Parameters: root - tracker directory; token - launch identity; revision - file inode and modification time.
    Returns: native state, start and finish in epoch seconds.
    """
    print(f"root={root} token={token} revision={revision}")
    sample = read_launch_status(root, token, include_finish=True)
    result = (sample.get("state"), parse_activity_epoch(sample.get("started_at")),
              parse_activity_epoch(sample.get("completed_at")))
    print(result)
    return result


def refresh_antigravity_age(published):
    """Apply a newer turn boundary while preserving this turn's pause-adjusted clock.

    Parameters: published - last eligible Antigravity title-bar clock sent by ACC.
    Returns: the original clock or a replacement for a native start or finish.
    """
    print(f"published={published}")
    root = Path(os.environ.get("CODEX_AGENT_TRACKER_STATE_DIR", Path.home() / ".local/state/codex-agent-tracker"))
    token = published.antigravity_token
    result = published
    try:
        info = launch_status_path(root, token).stat()
        state, start, end = _clock_sample(root, token, (info.st_ino, info.st_mtime_ns))
    except (OSError, ValueError, OverflowError):
        print(result)
        return result
    if state in ACTIVE and start and (not published.running or start > published.native_start):
        result = replace(published, running=True, since=start, rgb=RUN_TIMER_RGB, estimate_label="")
    elif end and (published.running or end > published.since):
        result = replace(published, running=False, since=end, estimate_label="",
                         rgb=ACTIVITY_AGE_RGB if published.running else published.rgb)
    print(result)
    return result
