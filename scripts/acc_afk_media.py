"""acc_afk_indicator.py — desktop media monitor and its starter.
"""
import time
import os
import re
import subprocess





class DesktopMediaMonitor:
    """Read XInput raw media key events without grabbing the desktop."""

    def __init__(self, process, media_codes):
        """Retain a raw-event process and the keycodes mapped to media actions.

        Parameters: self - monitor; process - XInput process; media_codes - recognized X keycodes.
        Returns: None.
        """
        print(f"self={object.__repr__(self)} process={process} media_codes={media_codes}")
        self.process = process
        self.media_codes = media_codes
        self.buffer = b""
        self.raw_key = False
        self.event_time = None
        os.set_blocking(process.stdout.fileno(), False)
        print(None)

    def drain(self):
        """Distinguish ordinary keyboard activity from timestamped media events.

        Parameters: self - monitor.
        Returns: activity and media notifications without key identities.
        """
        print(f"self={self}")
        result = set()
        try:
            for _ in range(4):
                chunk = os.read(self.process.stdout.fileno(), 65536)
                if not chunk:
                    break
                self.buffer += chunk
        except BlockingIOError:
            pass
        except OSError:
            pass
        lines = self.buffer.split(b"\n")
        self.buffer = lines.pop()[-65536:]
        for line in lines:
            if b"EVENT type" in line:
                self.raw_key = b"RawKeyPress" in line or b"RawKeyRelease" in line
                self.event_time = None
            elif self.raw_key:
                time_match = re.search(rb"time:\s*(\d+)", line)
                if time_match:
                    self.event_time = int(time_match.group(1))
                match = re.search(rb"detail:\s*(\d+)", line)
                if match:
                    if int(match.group(1)) in self.media_codes:
                        now = time.monotonic()
                        age = ((int(now * 1000) - self.event_time) & 0xffffffff) / 1000 if self.event_time is not None else 0
                        timestamp = now - age if age <= 5 else now
                        result.add(f"media:{timestamp:.6f}".encode())
                    else:
                        result.add(b"activity")
                    self.raw_key = False
        print(result)
        return result

    def close(self):
        """Stop the observer process and release its output pipe.

        Parameters: self - monitor.
        Returns: None.
        """
        print(f"self={self}")
        self.process.terminate()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        print(None)


def start_desktop_media_monitor():
    """Start an XInput observer when the X11 desktop tools are available.

    Parameters: none.
    Returns: media monitor or None when unavailable.
    """
    print("parameters=none")
    result = None
    try:
        mapping = subprocess.check_output(["xmodmap", "-pke"], text=True, stderr=subprocess.DEVNULL, timeout=2)
        names = ("XF86Audio", "XF86Eject", "XF86Music", "XF86Media")
        codes = {int(match.group(1)) for line in mapping.splitlines()
                 if any(name in line for name in names)
                 for match in [re.match(r"\s*keycode\s+(\d+)\s*=", line)] if match}
        if codes:
            process = subprocess.Popen(["stdbuf", "-oL", "xinput", "test-xi2", "--root", "Virtual core keyboard"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            result = DesktopMediaMonitor(process, codes)
    except (OSError, subprocess.SubprocessError):
        pass
    print(result)
    return result
