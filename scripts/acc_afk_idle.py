"""Connect the dashboard's monotonic clock to the native idle counter."""
import sys
import time

import acc_native


class _IdleClock:
    """Keep independent state for each dashboard watcher."""

    def __init__(self):
        """Create a fresh idle clock.
        Parameters: self - dashboard clock.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        self.state = {}
        print(None, file=sys.stderr)

    def dismissed(self):
        """Record a manual dismissal.
        Parameters: self - dashboard clock.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        self.state["captured"] = time.monotonic()
        print(None, file=sys.stderr)

    def idle_seconds(self, idle, activity, *, visible, sees_input):
        """Sample the desktop and captured input together.
        Parameters: self - clock; idle - X11 milliseconds; activity - events;
            visible - dashboard visibility; sees_input - input availability.
        Returns: corrected seconds or None while awaiting media confirmation.
        """
        print(f"self={object.__repr__(self)} idle={idle} activity=<redacted> visible={visible} sees_input={sees_input}", file=sys.stderr)
        self.state, result = acc_native.call(
            None, "idle_sample", clock=self.state, now=time.monotonic(), idle=idle,
            activity=[event.decode("ascii", "replace") for event in activity],
            visible=bool(visible), sees_input=bool(sees_input),
        )
        print(result, file=sys.stderr)
        return result
