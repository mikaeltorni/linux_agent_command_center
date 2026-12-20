"""Mounted USB operations for the shared ACC command dispatcher."""
import getpass
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import portable_usb
from portable_restore import restore
from portable_sessions import tracker_root


def require_volume(volumes):
    """Disallow missing and ambiguous USB destinations.
    Parameters: volumes - mounted USB paths and mount IDs.
    Returns: sole mounted volume.
    """
    print(f"volumes={volumes}", file=sys.stderr)
    if len(volumes) != 1:
        raise ValueError("Connect exactly one mounted USB stick")
    result = next(iter(volumes))
    print(result, file=sys.stderr)
    return result


def require_save(volume):
    """Find a single complete save on the mounted volume.
    Parameters: volume - mounted drive and mount ID.
    Returns: selected save path.
    """
    print(f"volume={volume}", file=sys.stderr)
    portable_usb.require_mount(volume)
    paths = [p for p in volume[0].glob("ACC-*.acc") if p.is_file() and not p.is_symlink()]
    if not paths:
        raise ValueError("No ACC saves on this USB stick")
    if len(paths) != 1:
        raise ValueError("More than one ACC save on this USB stick")
    print(paths[0], file=sys.stderr)
    return paths[0]


def unlock(volume, staging):
    """Unlock a USB save using a local or manually supplied recovery code.
    Parameters: volume - mounted drive and mount ID, staging - private temporary directory.
    Returns: decrypted path.
    """
    print(f"volume={volume}", file=sys.stderr)
    path = require_save(volume)
    key = tracker_root() / "transfer.key"
    target = Path(staging) / "snapshot.zip"
    for attempt in ("local", "prompt"):
        if attempt == "local" and not key.is_file():
            continue
        code = key.read_bytes().strip() if attempt == "local" else getpass.getpass(
            "Recovery code from source transfer.key: ").strip().encode()
        portable_usb.require_mount(volume)
        with target.open("wb") as stream:
            result = subprocess.run(
                ["gpg", "--homedir", staging, "--no-options", "--batch", "--pinentry-mode",
                 "loopback", "--no-symkey-cache", "--passphrase-fd", "0", "--output", "-",
                 "--decrypt", str(path)], input=code + b"\n", stdout=stream, stderr=subprocess.PIPE,
            )
        if result.returncode == 0:
            break
    else:
        raise ValueError("Incorrect recovery code or damaged save")
    portable_usb.require_mount(volume)
    print(target, file=sys.stderr)
    return target


def load(volume):
    """Import one save into local ACC state.
    Parameters: volume - mounted drive and mount ID.
    Returns: None
    """
    print(f"volume={volume}", file=sys.stderr)
    with tempfile.TemporaryDirectory() as staging:
        target = unlock(volume, staging)
        count = restore(target)
    print(f"Loaded {count} new consoles. Existing local sessions preserved.")
    print(None, file=sys.stderr)


def transfer(args):
    """Dispatch parsed transfer commands to the mounted drive.
    Parameters: args - dispatcher namespace.
    Returns: zero on success or one on failure.
    """
    print(f"args={args}", file=sys.stderr)
    try:
        volume = require_volume(portable_usb.mounted())
        if args.command == "save":
            path = portable_usb.save(volume)
            print(f"Saved {path}. Keep the recovery code separately: {tracker_root() / 'transfer.key'}")
        else:
            load(volume)
        result = 0
    except (OSError, EOFError, ValueError, KeyError, TypeError, sqlite3.Error,
            subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print(f"acc {args.command}: {error}", file=sys.stderr)
        result = 1
    print(result, file=sys.stderr)
    return result
