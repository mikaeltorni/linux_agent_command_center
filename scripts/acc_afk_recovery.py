"""acc_afk_indicator.py — remember window positions through monitor standby and restore them on wake."""
import ast
import acc_native
import json
import os
from pathlib import Path
import time

# A returning display can drop out again shortly after its first recovery.
RECOVERY_SETTLE_SECONDS = X11_WAKE_CHECK_SECONDS
# Slow or manually switched displays may return minutes after the first input.
RECOVERY_LIMIT_SECONDS = 600
SNAPSHOT_REFRESH_SECONDS = 60


def boot_identity():
    """Identify the running boot, because window IDs do not survive a reboot.
    Parameters: none.
    Returns: the kernel boot ID, or an empty string when unreadable.
    """
    print("parameters=none")
    try:
        result = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        result = ""
    print(result)
    return result


def read_recovery(path):
    """Load a recent snapshot left by an interrupted watcher.
    Parameters: path - recovery state file.
    Returns: layout, window snapshot and update time, or None when absent, old or invalid.
    """
    print(f"path={path}")
    result = None
    try:
        data = json.loads(path.read_text())
        age = time.monotonic() - data["updated"]
        if data["boot"] == boot_identity() and 0 <= age <= RECOVERY_LIMIT_SECONDS and data["windows"]:
            result = X11DisplayLayout(*ast.literal_eval(data["layout"])), data["windows"], data["updated"]
    except (OSError, ValueError, TypeError, KeyError, SyntaxError) as error:
        print(f"no recovery state: {error}")
    print(result)
    return result


def write_private_json(path, data):
    """Replace a state file privately, tolerating an unwritable directory.

    Parameters: path - state file; data - JSON-compatible content.
    Returns: None.
    """
    print(f"path={path} data={data}")
    temporary = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(data, stream)
        temporary.replace(path)
    except OSError as error:
        print(f"AFK window state not saved: {error}", flush=True)
    print(None)


def write_recovery(path, layout, windows):
    """Replace the recovery state privately.

    Parameters: path - recovery state file; layout - complete desktop; windows - helper snapshot.
    Returns: None.
    """
    print(f"path={path} layout={layout} windows={windows}")
    write_private_json(path, {"boot": boot_identity(), "updated": time.monotonic(),
                              "layout": repr(tuple(layout)), "windows": windows})
    print(None)


def _wake_layout(layout):
    """Encode Mutter sets and tuple-keyed positions for native comparison.
    Parameters: layout - optional desktop snapshot.
    Returns: JSON-compatible display state or None.
    """
    print("layout=<private display state>")
    result = None if layout is None else {
        "serial": layout.serial, "connected": list(layout.connected), "active": list(layout.active),
        "primary": list(layout.primary), "mode": layout.layout_mode, "usable": bool(layout.arguments),
        "positions": list(layout.positions.items()),
    }
    print(f"result=<layout> present={result is not None}")
    return result


class WindowRecovery:
    """Own the pre-standby desktop until its windows are back in place."""

    def __init__(self, path):
        """Resume a pending recovery from an earlier watcher.
        Parameters: self - watcher, path - recovery state file.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} path={path}")
        self.path = path
        self.layout = None
        self.windows = ""
        self.deadline = None
        self.limit = None
        self.refresh_at = None
        self.previous_layout = None
        self.retry = {}
        pending = read_recovery(path)
        if pending:
            self.layout, self.windows, updated = pending
            self.limit = self.deadline = updated + RECOVERY_LIMIT_SECONDS
        else:
            self.finish()
        print(None)

    def _advance(self, current, now=None, success=False):
        """Apply a native recovery decision to the retained display snapshot.
        Parameters: self - watcher, current - observed layout, now - optional poll time, success - placement result.
        Returns: pending flag and requested helper action.
        """
        print(f"self={object.__repr__(self)} current=<layout> now={now} success={success}")
        self.retry, invalidate, pending, action, self.deadline = acc_native.call(
            None, "wake_sample", saved=_wake_layout(self.layout), current=_wake_layout(current),
            retry=self.retry, windows=bool(self.windows), stable=current == self.previous_layout,
            now=now, limit=self.limit, deadline=self.deadline, settle=RECOVERY_SETTLE_SECONDS,
            success=success,
        )
        if invalidate:
            self.layout = self.layout._replace(serial=None)
            write_recovery(self.path, self.layout, self.windows)
        print((pending, action))
        return pending, action

    def capture(self, current):
        """Save window positions if the desktop stays unchanged during the capture.
        Parameters: current - layout read just before the capture.
        Returns: None.
        """
        print(f"current={current}")
        windows = exchange_window_positions("")
        after = read_x11_display_layout() if windows else None
        if after and after == current:
            self.layout, self.windows = current, windows
            write_recovery(self.path, current, windows)
        print(None)

    def standby(self):
        """Capture the desktop before the displays turn off, keeping an unfinished recovery.
        Parameters: self - watcher.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        current = read_x11_display_layout()
        if self._advance(current)[0]:
            write_recovery(self.path, self.layout, self.windows)
        else:
            self.finish()
            self.layout = current
            if current and current.arguments and len(current.positions) > 1:
                self.capture(current)
        self.deadline = self.previous_layout = None
        self.refresh_at = time.monotonic() + SNAPSHOT_REFRESH_SECONDS
        print(None)

    def refresh(self):
        """Follow windows that move during standby while every display is still present.
        Parameters: self - watcher.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.windows and time.monotonic() >= self.refresh_at:
            self.refresh_at = time.monotonic() + SNAPSHOT_REFRESH_SECONDS
            current = read_x11_display_layout()
            if self._advance(current)[0]:
                write_recovery(self.path, self.layout, self.windows)
            else:
                self.capture(current)
        print(None)

    def wake(self):
        """Start watching for display changes after input wakes the displays.
        Parameters: self - watcher.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.layout and self.layout.primary and self.layout.arguments:
            now = time.monotonic()
            self.deadline = now + RECOVERY_SETTLE_SECONDS
            self.limit = now + RECOVERY_LIMIT_SECONDS
            self.retry.update(attempts=0, next=0)
            if self.windows:
                write_recovery(self.path, self.layout, self.windows)
        print(None)

    def finish(self):
        """Forget the saved desktop so later window moves are left alone.
        Parameters: self - watcher.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        self.layout, self.windows, self.deadline = None, "", None
        self.retry = {}
        try:
            self.path.unlink(missing_ok=True)
        except OSError as error:
            print(f"AFK window recovery state not removed: {error}", flush=True)
        print(None)

    def tick(self):
        """Apply the helper action selected for this wake poll.
        Parameters: self - recovery watcher.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}")
        if self.deadline is not None:
            now = time.monotonic()
            if now >= self.deadline:
                self.finish()
            else:
                current = read_x11_display_layout()
                _, action = self._advance(current, now)
                if action == "layout":
                    restore_x11_display_layout(self.layout, current)
                elif action == "windows" and exchange_window_positions(self.windows):
                    self._advance(current, now, success=True)
                self.previous_layout = current
        print(None)
