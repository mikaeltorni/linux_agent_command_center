"""acc_afk_indicator.py — remember window positions through monitor standby and restore them on wake."""
import ast
import json
import os
from pathlib import Path
import time

# A returning display can drop out again shortly after its first recovery.
RECOVERY_SETTLE_SECONDS = X11_WAKE_CHECK_SECONDS
# Slow or manually switched displays may return minutes after the first input.
RECOVERY_LIMIT_SECONDS = 600
SNAPSHOT_REFRESH_SECONDS = 60
# Enabling a waking display can drop its link again, so the layout is retried a few times.
LAYOUT_RETRY_SECONDS = 5
LAYOUT_ATTEMPTS = 6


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


class WindowRecovery:
    """Own the pre-standby desktop until its windows are back in place."""

    def __init__(self, path):
        """Resume a pending recovery from an earlier watcher.
        Parameters: path - recovery state file.
        Returns: None.
        """
        print(f"path={path}")
        self.path = path
        self.layout = None
        self.windows = ""
        self.deadline = None
        self.limit = None
        self.refresh_at = None
        self.previous_layout = None
        self.layout_attempts = self.next_attempt = 0
        self.restored_serial = None
        pending = read_recovery(path)
        if pending:
            self.layout, self.windows, updated = pending
            self.limit = self.deadline = updated + RECOVERY_LIMIT_SECONDS
        else:
            self.finish()
        print(None)

    def observe(self, current):
        """Remember that the desktop changed, because Mutter can keep its serial across layouts.
        Parameters: current - latest layout or None.
        Returns: None.
        """
        print(f"current={current}")
        if (self.windows and current and not complete_desktop(self.layout, current)
                and (self.layout.serial is not None or self.restored_serial is not None)):
            # No current serial equals None, so the windows stay due for a restore.
            self.layout = self.layout._replace(serial=None)
            self.restored_serial = None
            write_recovery(self.path, self.layout, self.windows)
        print(None)

    def awaiting_restore(self, current):
        """Check whether the saved windows still have to be put back.
        Parameters: current - latest layout or None.
        Returns: whether replacing the snapshot now would lose the wanted positions.
        """
        print(f"current={current}")
        self.observe(current)
        result = bool(self.windows and (current is None or current.serial not in (
            self.layout.serial, self.restored_serial)))
        print(result)
        return result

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
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        current = read_x11_display_layout()
        if self.awaiting_restore(current):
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
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        if self.windows and time.monotonic() >= self.refresh_at:
            self.refresh_at = time.monotonic() + SNAPSHOT_REFRESH_SECONDS
            current = read_x11_display_layout()
            if self.awaiting_restore(current):
                write_recovery(self.path, self.layout, self.windows)
            else:
                self.capture(current)
        print(None)

    def wake(self):
        """Start watching for display changes after input wakes the displays.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        if self.layout and self.layout.primary and self.layout.arguments:
            now = time.monotonic()
            self.deadline = now + RECOVERY_SETTLE_SECONDS
            self.limit = now + RECOVERY_LIMIT_SECONDS
            self.layout_attempts = self.next_attempt = 0
            if self.windows:
                write_recovery(self.path, self.layout, self.windows)
        print(None)

    def finish(self):
        """Forget the saved desktop so later window moves are left alone.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        self.layout, self.windows, self.deadline = None, "", None
        self.restored_serial = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError as error:
            print(f"AFK window recovery state not removed: {error}", flush=True)
        print(None)

    def tick(self):
        """Restore the layout, then its windows, once each display configuration settles.
        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        if self.deadline is None:
            print(None)
            return
        now = time.monotonic()
        if now >= self.deadline:
            self.finish()
            print(None)
            return
        current = read_x11_display_layout()
        self.observe(current)
        if current and not complete_desktop(self.layout, current):
            self.deadline = min(self.limit, now + RECOVERY_SETTLE_SECONDS)
        # Let Mutter settle for a tick before acting on a configuration.
        if current and current == self.previous_layout:
            if layout_needs_restore(self.layout, current):
                if self.layout_attempts < LAYOUT_ATTEMPTS and now >= self.next_attempt:
                    self.layout_attempts += 1
                    self.next_attempt = now + LAYOUT_RETRY_SECONDS
                    restore_x11_display_layout(self.layout, current)
            elif (self.windows and self.restored_serial != current.serial
                  and matching_desktop(self.layout, current)):
                if exchange_window_positions(self.windows):
                    self.restored_serial = current.serial
                    self.deadline = min(self.limit, now + RECOVERY_SETTLE_SECONDS)
        self.previous_layout = current
        print(None)
