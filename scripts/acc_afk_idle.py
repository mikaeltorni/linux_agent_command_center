"""acc_afk_indicator.py — idle time that media keys do not reset."""
from __future__ import annotations

import math
import time


class _IdleClock:
    """Correct the X11 idle time for media keys and dismissed dashboards."""

    def __init__(self) -> None:
        """Start without any observed input.

        Parameters: none.
        Returns: None.
        """
        self.last_captured: float | None = None
        self._previous_idle: float | None = None
        self._offset: float = 0
        self._media_pending: float | None = None
        self._pending_reset: tuple[float, float] | None = None

    def dismissed(self) -> None:
        """Count idle time from now, as after real input.

        Parameters: none.
        Returns: None.
        """
        self.last_captured = time.monotonic()

    def _record_input(self, activity: set[bytes], visible: bool) -> None:
        """Remember real input, or the newest media key while the dashboard shows.

        Parameters: activity - captured input messages; visible - whether the dashboard is shown.
        Returns: None.
        """
        if b"activity" in activity:
            self.dismissed()
            self._offset = 0
            self._media_pending = None
            self._pending_reset = None
        elif visible:
            received_at = time.monotonic()
            media_times = [received_at] if b"media" in activity else []
            for message in activity:
                if message.startswith(b"media:"):
                    try:
                        timestamp = float(message[6:])
                    except ValueError:
                        continue
                    if math.isfinite(timestamp) and received_at - 5 <= timestamp <= received_at:
                        media_times.append(timestamp)
            if media_times:
                self._media_pending = max(media_times)

    def idle_seconds(
        self, idle: float | None, activity: set[bytes], *, visible: bool, sees_input: bool,
    ) -> float | None:
        """Return the corrected idle time after one X11 reading.

        Parameters: idle - X11 idle milliseconds, if known; activity - captured input messages;
            visible - whether the dashboard is shown; sees_input - whether an input source is connected.
        Returns: idle seconds, or None while a reset still needs its media key confirmed.
        """
        self._record_input(activity, visible)
        if self._pending_reset is not None:
            saved_idle, reset_time = self._pending_reset
            self._offset = saved_idle if (self._media_pending is not None and abs(self._media_pending - reset_time) < 0.35 and b"activity" not in activity) else 0
            self._pending_reset = None
            self._media_pending = None
        if idle is not None:
            if self._previous_idle is not None and idle < self._previous_idle:
                if self._media_pending is not None and abs(time.monotonic() - idle / 1000 - self._media_pending) < 0.35:
                    self._offset += self._previous_idle
                elif visible and sees_input and not activity:
                    self._pending_reset = (self._offset + self._previous_idle, time.monotonic() - idle / 1000)
                    self._media_pending = None
                    self._previous_idle = idle
                    return None
                else:
                    self._offset = 0
                self._media_pending = None
            self._previous_idle = idle
            idle += self._offset
        idle_seconds = idle / 1000 if idle is not None else 0
        if self.last_captured is not None:
            idle_seconds = min(idle_seconds, time.monotonic() - self.last_captured)
        return idle_seconds
