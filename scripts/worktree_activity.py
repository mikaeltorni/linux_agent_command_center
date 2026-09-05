"""Last file-change instant for an agent session's worktree.

Terminal activity ("when was this instance last opened / typed in") is a weak
proxy for "when did this work last move": a terminal that is merely open, or
one whose pane redrew, looks fresh while its files are hours old. This module
answers the stronger question the age label wants — **when were the files in
this worktree last changed** — from the worktree itself.

The instant is the newest of:

  - the modification time of every file ``git status`` reports as dirty
    (modified, staged, or untracked but not ignored), so an in-flight edit
    counts immediately, and
  - the ``HEAD`` commit time, so a clean tree still reports the moment its
    work landed instead of falling back to nothing.

Git is invoked with ``--no-optional-locks`` so probing never writes the index
under a user's concurrent git command. Results are cached per worktree for a
short TTL because the tracker monitor polls far faster than files change;
without it every tick would fork two git processes per live agent.

Components:
  - parse_status_paths: pure ``git status --porcelain -z`` path extraction.
  - newest_change_epoch: cached probe returning epoch seconds (0 when unknown).
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from acc_logging_utils import get_logger

logger = get_logger(__name__)

# Seconds a probed worktree instant is reused before re-running git. The label
# it feeds is rendered in whole seconds/minutes, so a short staleness is
# invisible while saving two subprocesses per agent per monitor tick.
DEFAULT_CACHE_TTL_SECONDS = 15.0

# Upper bound on dirty paths stat'ed per probe. A worktree with thousands of
# untracked files (a stray build output tree) must not turn one status line
# into thousands of stat calls; the newest mtime is virtually always in the
# first entries git prints anyway.
MAX_STATUS_PATHS = 400

# Hard limit for each git call so a slow or hung repository can never stall the
# monitor loop that owns outlines and lifecycle publishing.
GIT_TIMEOUT_SECONDS = 5.0

# path → (checked_at_monotonic, epoch_seconds)
_CACHE: dict[str, tuple[float, int]] = {}


def cache_ttl_seconds(environ: dict[str, str] | None = None) -> float:
    """Return the probe cache TTL, honoring ``ACC_WORKTREE_CHANGE_TTL_SECONDS``.

    Args:
        environ: Environment mapping to read; defaults to the process
            environment.

    Returns:
        A non-negative TTL in seconds, falling back to
        :data:`DEFAULT_CACHE_TTL_SECONDS` when unset or unparsable.
    """
    source = os.environ if environ is None else environ
    raw = str(source.get("ACC_WORKTREE_CHANGE_TTL_SECONDS", "")).strip()
    if not raw:
        return DEFAULT_CACHE_TTL_SECONDS
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_CACHE_TTL_SECONDS


def parse_status_paths(payload: str, *, limit: int = MAX_STATUS_PATHS) -> list[str]:
    """Return worktree-relative paths from ``git status --porcelain -z`` output.

    Each record is ``XY <path>`` terminated by NUL; a rename/copy record is
    followed by one extra NUL-terminated field (the original path), which is
    consumed so it is never mistaken for a status record.

    Args:
        payload: Raw NUL-separated status output.
        limit: Maximum number of paths to return.

    Returns:
        Up to ``limit`` changed paths, in git's order.
    """
    fields = [field for field in (payload or "").split("\0")]
    paths: list[str] = []
    index = 0
    while index < len(fields) and len(paths) < limit:
        record = fields[index]
        index += 1
        if len(record) < 4:
            continue
        status, path = record[:2], record[3:]
        if not path:
            continue
        paths.append(path)
        if "R" in status or "C" in status:
            index += 1  # skip the rename/copy source path
    return paths


def _run_git(
    args: list[str],
    *,
    cwd: str,
    run: Callable[..., Any] | None = None,
) -> str:
    """Run one read-only git command in ``cwd`` and return stdout (``""`` on failure).

    Args:
        args: Git arguments after the shared ``--no-optional-locks`` flag.
        cwd: Worktree directory to run in.
        run: Injectable ``subprocess.run`` replacement for tests.

    Returns:
        Captured stdout, or ``""`` when git is missing, fails, or times out.
    """
    runner = run or subprocess.run
    try:
        result = runner(
            ["git", "--no-optional-locks", "-C", cwd, *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug("git probe failed cwd=%s args=%s error=%s", cwd, args, error)
        return ""
    if getattr(result, "returncode", 1) != 0:
        return ""
    return getattr(result, "stdout", "") or ""


def _newest_mtime(root: Path, paths: Iterable[str]) -> int:
    """Return the newest mtime among ``paths`` under ``root`` (0 when none exist)."""
    newest = 0
    for relative in paths:
        try:
            stamp = int((root / relative).stat().st_mtime)
        except OSError:
            continue
        newest = max(newest, stamp)
    return newest


def newest_change_epoch(
    path: str | os.PathLike[str] | None,
    *,
    run: Callable[..., Any] | None = None,
    cache: dict[str, tuple[float, int]] | None = None,
    ttl: float | None = None,
    now: float | None = None,
) -> int:
    """Return when files in one worktree last changed, in epoch seconds.

    Args:
        path: Worktree (or plain project) directory of an agent session.
        run: Injectable ``subprocess.run`` for tests.
        cache: Injectable cache store for tests; defaults to the module cache.
        ttl: Cache lifetime override in seconds.
        now: Monotonic-clock override used for cache expiry (tests).

    Returns:
        Epoch seconds of the newest change (dirty file mtime or ``HEAD`` commit
        time), the directory's own mtime when git cannot answer, or ``0`` when
        the path is missing or unreadable.
    """
    raw = str(path or "").strip()
    if not raw:
        return 0
    root = Path(raw)
    store = _CACHE if cache is None else cache
    lifetime = cache_ttl_seconds() if ttl is None else max(0.0, float(ttl))
    moment = time.monotonic() if now is None else float(now)
    cached = store.get(raw)
    if cached is not None and (moment - cached[0]) < lifetime:
        return cached[1]
    if not root.is_dir():
        logger.debug("worktree missing for change probe path=%s", raw)
        store[raw] = (moment, 0)
        return 0

    status = _run_git(
        ["status", "--porcelain", "-z"], cwd=str(root), run=run
    )
    newest = _newest_mtime(root, parse_status_paths(status))
    head = _run_git(["log", "-1", "--format=%ct"], cwd=str(root), run=run).strip()
    if head:
        try:
            newest = max(newest, int(head))
        except ValueError:
            logger.debug("unparsable HEAD timestamp path=%s value=%r", raw, head)
    if newest <= 0:
        # Not a git worktree (or an empty repository): the directory's own
        # mtime still moves when files are added or removed inside it.
        try:
            newest = int(root.stat().st_mtime)
        except OSError as error:
            logger.warning("worktree change probe failed path=%s error=%s", raw, error)
            newest = 0
    store[raw] = (moment, newest)
    return newest


def newest_change_epochs(
    paths: Iterable[str],
    *,
    run: Callable[..., Any] | None = None,
    cache: dict[str, tuple[float, int]] | None = None,
    ttl: float | None = None,
    now: float | None = None,
) -> dict[str, int]:
    """Probe several worktrees once each, reusing the shared cache.

    Args:
        paths: Worktree directories; duplicates are probed a single time.
        run: Injectable ``subprocess.run`` for tests.
        cache: Injectable cache store for tests.
        ttl: Cache lifetime override in seconds.
        now: Monotonic-clock override (tests).

    Returns:
        Mapping of each distinct non-empty path to its newest change instant.
    """
    resolved: dict[str, int] = {}
    for candidate in paths or ():
        key = str(candidate or "").strip()
        if not key or key in resolved:
            continue
        resolved[key] = newest_change_epoch(
            key, run=run, cache=cache, ttl=ttl, now=now
        )
    return resolved
