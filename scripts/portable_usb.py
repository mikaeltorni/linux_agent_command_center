"""Mounted USB discovery and encrypted snapshots for ACC consoles."""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from portable_sessions import export_sessions, tracker_root


def devices():
    """Read the block-device tree with parent transport.
    Parameters: none
    Returns: Linux block devices.
    """
    print("parameters=none", file=sys.stderr)
    raw = subprocess.check_output(["lsblk", "-J", "-o", "NAME,TRAN,MOUNTPOINTS"])
    result = json.loads(raw)["blockdevices"]
    print(f"<private mount inventory:{len(result)}>", file=sys.stderr)
    return result


def mount_id(path):
    """Distinguish a new mount from a reused directory.
    Parameters: path - candidate mount point.
    Returns: mount identity or None.
    """
    print(f"path={path}", file=sys.stderr)
    result = None
    if path.is_mount() and path.resolve() == path:
        result = subprocess.check_output(
            ["findmnt", "-n", "-o", "ID", "--mountpoint", str(path)], text=True
        ).strip()
    print(result, file=sys.stderr)
    return result


def mounted():
    """Identify mounted volumes descending from USB devices.
    Parameters: none
    Returns: set of mount paths paired with mount IDs.
    """
    print("parameters=none", file=sys.stderr)
    pending = [(node, False) for node in devices()]
    result = set()
    while pending:
        node, inherited = pending.pop()
        usb = inherited or node.get("tran") == "usb"
        pending.extend((child, usb) for child in node.get("children", []))
        if usb:
            for name in node.get("mountpoints") or []:
                if name and name.startswith("/") and name != "/":
                    path = Path(name)
                    if identity := mount_id(path):
                        result.add((path, identity))
    print(result, file=sys.stderr)
    return result


def recovery_key(root):
    """Create one private high-entropy code for this source computer.
    Parameters: root - tracker state.
    Returns: private recovery code bytes.
    """
    print(f"root={root}", file=sys.stderr)
    path = root / "transfer.key"
    try:
        with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
            stream.write(secrets.token_urlsafe(32).encode() + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        pass
    key = path.read_bytes().strip()
    if len(key) < 32 or path.stat().st_mode & 0o077:
        raise ValueError("Check private transfer.key contents and permissions")
    print("<private recovery code>", file=sys.stderr)
    return key


def require_mount(volume):
    """Reject an unplugged or replaced stick.
    Parameters: volume - mount path and original mount ID.
    Returns: None
    """
    print(f"volume={volume}", file=sys.stderr)
    path, identity = volume
    if not identity or mount_id(path) != identity:
        raise ValueError("USB stick is no longer mounted")
    print(None, file=sys.stderr)


def save(volume):
    """Publish a complete encrypted snapshot atomically on one USB stick.
    Parameters: volume - discovered mount path and ID.
    Returns: dated save path.
    """
    print(f"volume={volume}", file=sys.stderr)
    require_mount(volume)
    drive, _ = volume
    root = tracker_root()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"ACC-{stamp}-{secrets.token_hex(4)}.acc"
    with tempfile.TemporaryDirectory(dir=root) as staging:
        source = Path(staging) / "snapshot.zip"
        export_sessions(source)
        key = recovery_key(root)
        fd = os.open(drive, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            require_mount(volume)
            with tempfile.NamedTemporaryFile(dir=f"/proc/self/fd/{fd}", suffix=".tmp",
                                             delete=False) as stream:
                temp = Path(stream.name)
                try:
                    subprocess.run(
                        ["gpg", "--homedir", staging, "--no-options", "--batch", "--pinentry-mode", "loopback",
                         "--passphrase-fd", "0", "--no-symkey-cache", "--compress-algo", "none",
                         "--output", "-", "--symmetric", str(source)],
                        input=key + b"\n", stdout=stream, check=True,
                    )
                    os.fsync(stream.fileno())
                    require_mount(volume)
                    os.rename(temp.name, name, src_dir_fd=fd, dst_dir_fd=fd)
                    os.fsync(fd)
                finally:
                    temp.unlink(missing_ok=True)
        finally:
            os.close(fd)
    result = drive / name
    print(result, file=sys.stderr)
    return result


def poll(seen):
    """Save once for each newly mounted USB volume.
    Parameters: seen - mounts handled on the previous scan.
    Returns: mounts handled on this scan.
    """
    print(f"seen={seen}", file=sys.stderr)
    current = mounted()
    for volume in current - seen:
        if (tracker_root() / "sessions/registry.json").is_file():
            try:
                save(volume)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                print(f"ACC USB backup failed: {error}", flush=True)
    print(current, file=sys.stderr)
    return current


if __name__ == "__main__":
    previous = set()
    while True:
        previous = poll(previous)
        time.sleep(5)
