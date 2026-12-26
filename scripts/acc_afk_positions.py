"""Keep the desktop helper and private file access outside the Rust position tracker."""
import json
import sys
import time

import acc_native


class WindowPositions:
    """Track desktop placements across logins and monitor changes."""

    def __init__(self, path):
        """Load the last private snapshot and initialize the native watcher.
        Parameters: self - watcher, path - position state file.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} path={path}", file=sys.stderr)
        self.path = path
        self.next_poll = 0
        try:
            text = path.read_text()
        except (OSError, ValueError):
            text = ""
        self.memory, save = acc_native.call(
            None, "positions_start", args=[text, boot_identity(), time.monotonic()]
        )
        if save:
            write_private_json(self.path, self.memory["saved"])
        print(None, file=sys.stderr)

    def tick(self, idle=0):
        """Sample the desktop and report placement outcomes to the watcher.
        Parameters: self - watcher, idle - seconds without input.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} idle={idle}", file=sys.stderr)
        now = time.monotonic()
        if now >= self.next_poll:
            try:
                desktop = json.loads(run_window_helper("describe"))
                if not desktop["monitors"]:
                    desktop = None
            except (ValueError, KeyError, TypeError):
                desktop = None
            outcomes = []
            while True:
                result = acc_native.call(
                    None, "positions_tick", memory=self.memory, desktop=desktop,
                    now=now, idle=idle, outcomes=outcomes,
                )
                if "place" not in result:
                    break
                outcomes.append(bool(run_window_helper("place", json.dumps(result["place"]))))
            self.memory = result["memory"]
            self.next_poll = result["next"]
            if result["save"]:
                write_private_json(self.path, self.memory["saved"])
        print(None, file=sys.stderr)
