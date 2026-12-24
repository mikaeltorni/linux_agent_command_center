"""kitty_outline_poll_pace.py - how often the outline helper samples windows.

Full monitor rate matters only while something moves. Sampling every terminal at
that rate around the clock kept most of a CPU core busy on an idle desktop.
"""
from __future__ import annotations

import sys
from typing import Any

# Slow enough to idle cheaply, fast enough for the ready glow to pulse smoothly.
IDLE_POLL_SECONDS = 1 / 30
# Keep the full rate briefly after the last change so a paused drag stays smooth.
MOVING_HOLD_SECONDS = 0.5


class PollPace:
    """Choose the full or the idle poll interval from what the last polls saw."""

    def __init__(self, full_seconds: float) -> None:
        """Start at the full rate.

        Parameters: self - poll pace; full_seconds - interval while windows move.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} full_seconds={full_seconds}", file=sys.stderr)
        self.full_seconds = full_seconds
        self._snapshot: Any = None
        self._changed_at: float | None = None
        print(None, file=sys.stderr)

    def seen(self, snapshot: Any, now: float) -> None:
        """Remember one poll result and when it last differed.

        Parameters: self - poll pace; snapshot - comparable poll result; now - monotonic seconds.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} snapshot={snapshot} now={now}", file=sys.stderr)
        if self._changed_at is None or snapshot != self._snapshot:
            self._snapshot, self._changed_at = snapshot, now
        print(None, file=sys.stderr)

    def interval(self, now: float, editing: bool) -> float:
        """Return the seconds between polls right now.

        Parameters: self - poll pace; now - monotonic seconds; editing - whether a title is being typed.
        Returns: poll interval in seconds.
        """
        print(f"self={object.__repr__(self)} now={now} editing={editing}", file=sys.stderr)
        moving = self._changed_at is None or now - self._changed_at < MOVING_HOLD_SECONDS
        result = self.full_seconds if moving or editing else max(self.full_seconds, IDLE_POLL_SECONDS)
        print(result, file=sys.stderr)
        return result
