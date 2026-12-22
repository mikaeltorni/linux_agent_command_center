"""Mounted USB operations for the shared ACC command dispatcher."""
import getpass
import shutil
import re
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


def parse_choice(raw):
    """Convert the single menu answer into a number.
    Parameters: raw - terminal choice.
    Returns: numeric selection.
    """
    print(f"raw={raw}", file=sys.stderr)
    if not raw.strip().isdecimal():
        raise ValueError("Select a save by number")
    number = int(raw)
    print(number, file=sys.stderr)
    return number


def require_choice(number, count):
    """Reject selections outside the visible menu.
    Parameters: number - one-based choice, count - displayed save count.
    Returns: None
    """
    print(f"number={number} count={count}", file=sys.stderr)
    if not 1 <= number <= count:
        raise ValueError("Select a listed save")
    print(None, file=sys.stderr)


def require_save(volume):
    """Discover completed ACC filenames on the selected stick.
    Parameters: volume - mounted drive and mount ID.
    Returns: newest-first save paths.
    """
    print(f"volume={volume}", file=sys.stderr)
    portable_usb.require_mount(volume)
    paths = sorted((p for p in volume[0].glob("ACC-*.acc")
                    if re.fullmatch(r"ACC-[0-9]{8}T[0-9]{12}Z-[a-f0-9]{8}\.acc", p.name)
                    and p.is_file() and not p.is_symlink()), reverse=True)
    if not paths:
        raise ValueError("No ACC saves on this USB stick")
    print(paths, file=sys.stderr)
    return paths


def select_save(volume):
    """Offer the dated list, choosing the sole save automatically.
    Parameters: volume - mounted drive and mount ID.
    Returns: selected file.
    """
    print(f"volume={volume}", file=sys.stderr)
    paths = require_save(volume)
    print("Console saves (UTC, newest first)")
    for index, path in enumerate(paths, 1):
        print(f"{index}. {path.name}")
    number = parse_choice(input("Save number: ")) if len(paths) > 1 else 1
    require_choice(number, len(paths))
    result = paths[number - 1]
    print(result, file=sys.stderr)
    return result


def unlock(volume, staging):
    """Unlock a USB save using a local or manually supplied recovery code.
    Parameters: volume - mounted drive and mount ID, staging - private temporary directory.
    Returns: decrypted path and matching encrypted copy.
    """
    print(f"volume={volume} staging={staging}", file=sys.stderr)
    path = select_save(volume)
    incoming = Path(staging) / "incoming.acc"
    portable_usb.require_mount(volume)
    shutil.copyfile(path, incoming)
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
                 "--decrypt", str(incoming)], input=code + b"\n", stdout=stream, stderr=subprocess.PIPE,
            )
        if result.returncode == 0:
            break
    else:
        raise ValueError("Incorrect recovery code or damaged save")
    portable_usb.require_mount(volume)
    print((target, incoming), file=sys.stderr)
    return target, incoming


def load(volume):
    """Import one save into local ACC state.
    Parameters: volume - mounted drive and mount ID.
    Returns: None
    """
    print(f"volume={volume}", file=sys.stderr)
    with tempfile.TemporaryDirectory() as staging:
        target, incoming = unlock(volume, staging)
        count = restore(target, incoming)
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
