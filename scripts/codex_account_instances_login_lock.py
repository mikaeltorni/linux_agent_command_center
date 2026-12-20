"""scripts/codex_account_instances.py — login_lock slice.
"""
from __future__ import annotations

import fcntl
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Literal




def _login_lock_dir() -> Path:
    """Return the directory holding login-console locks and markers.

    Parameters: none.
    Returns: the ``codex-login`` directory under the tracker state directory.
    """
    print("parameters=none", file=sys.stderr)
    directory = _state_dir() / "codex-login"
    print(directory, file=sys.stderr)
    return directory


def _console_lock_path(instance_id: int) -> Path:
    """Return the lock a login console holds for one account.

    Parameters: instance_id - registered Codex instance id.
    Returns: the per-account lock file path.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    path = _login_lock_dir() / f"instance-{instance_id}.lock"
    print(path, file=sys.stderr)
    return path


def _console_opening_marker(instance_id: int) -> Path:
    """Return the marker written while a console window is starting.

    Parameters: instance_id - registered Codex instance id.
    Returns: the per-account opening marker path.
    """
    print(f"instance_id={instance_id}", file=sys.stderr)
    path = _login_lock_dir() / f"instance-{instance_id}.opening"
    print(path, file=sys.stderr)
    return path


@contextmanager
def _exclusive_lock(path: Path, *, blocking: bool) -> Iterator[bool]:
    """Hold an exclusive ``flock`` on ``path`` for the ``with`` body.

    Parameters: path - lock file; blocking - wait for the lock when True.
    Returns: a context yielding True when the lock is held, False when a
        non-blocking attempt found it taken.
    """
    print(f"path={path} blocking={blocking}", file=sys.stderr)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            print(False, file=sys.stderr)
            yield False
            return
        try:
            print(True, file=sys.stderr)
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    print(None, file=sys.stderr)
