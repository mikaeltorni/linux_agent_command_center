"""acc_afk_indicator.py — X11 monitor standby and the window layout it must keep."""
from __future__ import annotations

from pathlib import Path


class _MonitorStandby:
    """Switch monitors off when idle and restore windows after they wake."""

    def __init__(self, state: Path) -> None:
        """Load the saved window layout.

        Parameters: state - tracker state directory.
        Returns: None.
        """
        # None allows a request this idle period, False records a failed request.
        self.saved: bool | None = None
        self._settings = state / "settings.json"
        self._recovery = WindowRecovery(state / "afk-window-recovery.json")
        self._positions = WindowPositions(state / "afk-window-positions.json")

    def update(self, idle_seconds: float, *, input_known: bool) -> None:
        """Apply standby, wake and window recovery for the current idle time.

        Parameters: idle_seconds - corrected idle time; input_known - whether that time is trustworthy.
        Returns: None.
        """
        standby_seconds = read_afk_timeout(self._settings)
        standby_due = idle_seconds >= standby_seconds
        if standby_due and self.saved is None:
            self._recovery.standby()
            self.saved = set_x11_display_power(awake=False)
        elif standby_due and self.saved:
            self._recovery.refresh()
        elif not standby_due and input_known:
            if not self.saved or set_x11_display_power(awake=True):
                if self.saved:
                    self._recovery.wake()
                self.saved = None
        if not self.saved:
            self._recovery.tick()
            # Standby recovery owns the windows until it finishes.
            if self._recovery.deadline is None:
                self._positions.tick(idle_seconds)
