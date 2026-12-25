"""Tell cheaply whether a checkout's branch or its remote branches moved.

Reading a few file times replaces three Git processes per check. Callers fall
back to Git whenever a checkout cannot be described this way.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _file_state(path: str) -> tuple[int, int, int] | None:
    """Identify one version of a file; Git replaces its files by renaming.

    Parameters: path - file to inspect.
    Returns: inode, size and modification time, or None when it is missing.
    """
    print(f"path={path}", file=sys.stderr)
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        print(None, file=sys.stderr)
        return None
    result = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
    print(result, file=sys.stderr)
    return result


def _raise(error: OSError) -> None:
    """Stop a directory walk that cannot see everything, unless nothing is there.

    Parameters: error - failure reported by ``os.walk``.
    Returns: None for a missing directory; otherwise the error is raised.
    """
    print(f"error={error}", file=sys.stderr)
    if not isinstance(error, FileNotFoundError):
        raise error
    print(None, file=sys.stderr)


def checkout_signature(checkout: str) -> tuple[object, ...] | None:
    """Describe the refs that decide a branch's unpublished commits.

    Parameters: checkout - root directory of a primary or linked checkout.
    Returns: value that changes with HEAD, its branch, that branch's log or any
        remote branch; None when Git itself must be asked.
    """
    print(f"checkout={checkout}", file=sys.stderr)
    result = None
    try:
        gitdir = Path(checkout, ".git")
        if gitdir.is_file():
            pointer = gitdir.read_text(encoding="utf-8").strip()
            gitdir = Path(checkout, pointer.removeprefix("gitdir:").strip())
        head = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        shared = gitdir / "commondir"
        common = gitdir / shared.read_text(encoding="utf-8").strip() if shared.is_file() else gitdir
        # Reftable repositories keep refs in one other place, so ask Git there.
        if head.startswith("ref: refs/heads/") and not (common / "reftable").exists():
            ref = head.removeprefix("ref: ")
            files = [common / ref, common / "logs" / ref, common / "packed-refs", common / "shallow"]
            remotes = sorted(
                os.path.join(root, name)
                for root, _dirs, names in os.walk(common / "refs" / "remotes", onerror=_raise)
                for name in names
            )
            states = tuple((str(path), _file_state(str(path))) for path in (*files, *remotes))
            result = (head, *states)
    except (OSError, UnicodeError):
        result = None
    print(result is not None, file=sys.stderr)
    return result
