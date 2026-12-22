"""acc_afk_indicator.py - remember exact window positions across reboots."""
import json
import time

POSITION_POLL_SECONDS = 3
POSITION_CAPTURE_SECONDS = 60
# ACC and Notes may spend five seconds placing a terminal they just opened.
POSITION_SETTLE_SECONDS = 8
# A title may still be loading, so matching windows by order waits longer.
POSITION_ORDER_SECONDS = 20
POSITION_LOGIN_SECONDS = 600
# Active use for this long without a saved monitor makes the new layout normal.
POSITION_LAYOUT_SECONDS = 1800
POSITION_FIELDS = {"key", "title", "workspace", "monitor", "placement"}


def parse_positions(text):
    """Decode a saved position file.

    Parameters: text - file content.
    Returns: the validated state, or None when it is unusable.
    """
    print(f"text_length={len(text)}")
    try:
        data = json.loads(text)
        records = [*data["windows"].values(), *data["closed"], *data["pending"]]
        valid = (isinstance(data["boot"], str) and isinstance(data["until"], (int, float))
                 and isinstance(data["monitors"], list)
                 and all(POSITION_FIELDS <= record.keys() for record in records))
        result = data if valid else None
    except (ValueError, KeyError, TypeError, AttributeError):
        result = None
    print(result)
    return result


def read_desktop():
    """Read the current monitors and restorable windows.

    Parameters: none.
    Returns: the desktop description, or None when unavailable.
    """
    print("parameters=none")
    try:
        data = json.loads(run_window_helper("describe"))
        result = data if data["monitors"] else None
    except (ValueError, KeyError, TypeError):
        result = None
    print(result)
    return result


def match_positions(pending, windows):
    """Pair saved records with reopened windows, by title and then by order.

    Parameters: pending - saved records; windows - unhandled live windows by XID.
    Returns: XIDs mapped to their record and whether the title matched.
    """
    print(f"pending={pending} windows={windows}")
    left, result = list(pending), {}
    for by_title in (True, False):
        for xid, live in windows.items():
            if xid in result:
                continue
            for record in left:
                if record["key"] == live["key"] and (not by_title or record["title"] == live["title"]):
                    result[xid] = (record, by_title)
                    left.remove(record)
                    break
    print(result)
    return result


class WindowPositions:
    """Save window positions while working and return them after login."""

    def __init__(self, path):
        """Load saved positions; those of an earlier boot wait for their windows.

        Parameters: path - position state file.
        Returns: None.
        """
        print(f"path={path}")
        self.path = path
        self.boot = boot_identity()
        self.windows, self.closed, self.pending, self.monitors = {}, [], [], []
        self.until = self.next_poll = self.next_capture = 0
        self.last_poll = None
        self.seen = {}
        self.displaced = False
        self.missing_seconds = 0
        try:
            saved = parse_positions(path.read_text())
        except (OSError, ValueError):
            saved = None
        if saved:
            self.monitors, self.pending = saved["monitors"], saved["pending"]
            if saved["boot"] == self.boot:
                self.windows, self.closed, self.until = saved["windows"], saved["closed"], saved["until"]
            else:
                self.pending = [*saved["windows"].values(), *saved["closed"], *self.pending]
                self.until = time.monotonic() + POSITION_LOGIN_SECONDS
                self.save()
        print(None)

    def save(self):
        """Write the current state privately.

        Parameters: none.
        Returns: None.
        """
        print("parameters=none")
        write_private_json(self.path, {
            "boot": self.boot, "until": self.until, "monitors": self.monitors,
            "windows": self.windows, "closed": self.closed, "pending": self.pending})
        print(None)

    def settled(self, desktop, now):
        """Measure how long each window and the monitors have stayed unchanged.

        Parameters: desktop - current description; now - monotonic time.
        Returns: unchanged seconds by XID.
        """
        print(f"now={now}")
        seen = {}
        for xid, live in desktop["windows"].items():
            signature = [desktop["monitors"], live["key"], live["workspace"], live["placement"]]
            previous = self.seen.get(xid)
            seen[xid] = previous if previous and previous[0] == signature else (signature, now)
        self.seen = seen
        result = {xid: now - since for xid, (_signature, since) in seen.items()}
        print(result)
        return result

    def restore_login(self, desktop, ages):
        """Return reopened windows that have settled to their saved positions.

        Parameters: desktop - current description; ages - unchanged seconds by XID.
        Returns: XIDs that still wait or were just placed.
        """
        print(f"ages={ages}")
        fresh = {xid: live for xid, live in desktop["windows"].items()
                 if self.windows.get(xid, {}).get("key") != live["key"]}
        matches = match_positions(self.pending, fresh)
        ready = {xid: record for xid, (record, by_title) in matches.items()
                 if record["monitor"] in desktop["monitors"]
                 and ages[xid] >= (POSITION_SETTLE_SECONDS if by_title else POSITION_ORDER_SECONDS)}
        if ready and run_window_helper("place", json.dumps(ready)):
            for xid, record in ready.items():
                self.pending.remove(record)
                self.windows[xid] = record
            self.save()
        result = set(matches)
        print(result)
        return result

    def restore_displaced(self, desktop, ages):
        """Return windows that moved while one of their monitors was missing.

        Parameters: desktop - complete desktop description; ages - unchanged seconds by XID.
        Returns: whether windows still wait for the desktop to settle.
        """
        print(f"ages={ages}")
        moved = {xid: self.windows[xid] for xid, live in desktop["windows"].items()
                 if self.windows.get(xid, {}).get("key") == live["key"]
                 and any(self.windows[xid][name] != live[name] for name in ("workspace", "placement"))}
        waiting = any(ages[xid] < POSITION_SETTLE_SECONDS for xid in moved)
        result = bool(moved) and (waiting or not run_window_helper("place", json.dumps(moved)))
        print(result)
        return result

    def layout_is_complete(self, desktop, elapsed, idle):
        """Check for every saved monitor, accepting a lasting layout change.

        Parameters: desktop - current description; elapsed - seconds since the last poll;
            idle - seconds without input.
        Returns: whether positions on this desktop may be trusted.
        """
        print(f"elapsed={elapsed} idle={idle}")
        result = all(monitor in desktop["monitors"] for monitor in self.monitors)
        if result:
            self.missing_seconds = 0
        else:
            self.displaced = True
            if idle < POSITION_CAPTURE_SECONDS:
                self.missing_seconds += elapsed
            if self.missing_seconds >= POSITION_LAYOUT_SECONDS:
                self.displaced, self.missing_seconds, result = False, 0, True
        print(result)
        return result

    def capture(self, desktop, waiting):
        """Save current positions, keeping just-closed windows for one more round.

        Parameters: desktop - trusted description; waiting - XIDs not yet restored.
        Returns: None.
        """
        print(f"waiting={waiting}")
        live = desktop["windows"]
        # Windows close one by one during shutdown, before this watcher stops.
        self.closed = [record for xid, record in self.windows.items() if xid not in live]
        self.windows = {xid: record for xid, record in live.items() if xid not in waiting}
        self.monitors = desktop["monitors"]
        self.save()
        print(None)

    def tick(self, idle=0):
        """Restore waiting windows and save the others when due.

        Parameters: idle - seconds without input.
        Returns: None.
        """
        print(f"idle={idle}")
        now = time.monotonic()
        if now < self.next_poll:
            print(None)
            return
        elapsed = now - (now if self.last_poll is None else self.last_poll)
        self.last_poll = now
        desktop = read_desktop()
        if desktop:
            if self.pending and now >= self.until:
                self.pending = []
                self.save()
            ages = self.settled(desktop, now)
            complete = self.layout_is_complete(desktop, elapsed, idle)
            waiting = self.restore_login(desktop, ages) if self.pending else set()
            if complete and self.displaced:
                self.displaced = self.restore_displaced(desktop, ages)
                # Let Mutter apply the moves before trusting positions again.
                self.next_capture = now + POSITION_SETTLE_SECONDS
            elif complete and now >= self.next_capture:
                self.capture(desktop, waiting)
                self.next_capture = now + POSITION_CAPTURE_SECONDS
        fast = self.pending or self.displaced
        self.next_poll = now + POSITION_POLL_SECONDS if fast else max(self.next_capture, now + POSITION_POLL_SECONDS)
        print(None)
