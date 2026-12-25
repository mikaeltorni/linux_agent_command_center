"""ACC-owned local Git worktree counts and asynchronous TTL cache.

Use ``compute_behind_count(path)`` for primary-branch lag or
``compute_unpushed_count(path)`` for commits absent from all tracked remote
branches. Use ``cache.prime(paths)`` then ``cache.peek(path)`` for non-blocking
UI reads. All Git probes are local and read-only.

Installed beside the ACC tracker as ``worktree_behind.py`` for downstream UIs.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Iterable
from logging import Logger
from pathlib import Path
from typing import Callable

from acc_logging_utils import get_logger, log_call

logger = get_logger(__name__)
_GIT_TIMEOUT_SECONDS = 1.0

# Behind-counts move only when someone commits to the primary branch, which is
# rarer than the working-tree churn the diffstat cache tracks. A minute keeps
# Git essentially idle while still feeling live for a human watching a merge
# land in another window.
_BEHIND_TTL_SECONDS = 60.0
# A cold cache lists every open checkout at once; one thread each starves the UI.
_MAX_REFRESH_WORKERS = 4


def _run_git(runner, cwd: str, args: list[str], *, timeout: float) -> str:
    """Run read-only local Git with a bounded timeout; return empty on failure."""
    try:
        result = runner(["git", "--no-optional-locks", *args], cwd=cwd,
                        capture_output=True, text=True, check=False, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        logger.debug("behind Git probe failed cwd=%s args=%s error=%s", cwd, args, error)
        return ""
    if result.returncode:
        logger.debug("behind Git probe failed cwd=%s args=%s code=%s", cwd, args, result.returncode)
        return ""
    return result.stdout or ""


def _resolve_path(path: str | Path | None) -> str | None:
    """Return ``path`` as an absolute resolved string, or ``None``.

    Args:
        path: A checkout path, possibly ``None``, blank, or ``~``-relative.

    Returns:
        The resolved absolute path, or ``None`` when there is nothing usable to
        resolve.
    """
    if path is None:
        return None
    text = str(path).strip()
    if not text:
        return None
    try:
        return str(Path(text).expanduser().resolve(strict=False))
    except OSError:
        return None


@log_call(logger)
def compute_behind_count(
    worktree_path: str | Path | None,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    timeout: float = _GIT_TIMEOUT_SECONDS,
) -> int | None:
    """Return how many primary-branch commits ``worktree_path`` is missing.

    Strictly best effort and strictly local: no fetch runs, so the answer
    reflects the last known local state of the primary branch.

    Args:
        worktree_path: A checkout directory — normally a linked worktree under
            the shared ``.worktrees`` store, but the repository's main checkout
            is accepted too (it *is* the primary branch, so it answers ``0``).
        runner: Subprocess runner (injectable for tests).
        timeout: Per-command timeout in seconds.

    Returns:
        The behind-count as a non-negative ``int``; ``0`` when the checkout is
        level with (or ahead of) the primary branch. ``None`` when the question
        cannot be answered: no such path, not a Git checkout, the main working
        tree is detached, the path is not one of the repository's worktrees, or
        any Git command failed or timed out.
    """
    resolved = _resolve_path(worktree_path)
    if resolved is None:
        return None
    porcelain = _run_git(runner, resolved, ["worktree", "list", "--porcelain", "-z"], timeout=timeout)
    records = []
    for block in porcelain.split("\0\0"):
        fields = block.split("\0")
        path = next((f.removeprefix("worktree ") for f in fields if f.startswith("worktree ")), None)
        branch = next((f.removeprefix("branch ") for f in fields if f.startswith("branch refs/heads/")), None)
        if path:
            records.append((_resolve_path(path), branch))
    if not records or not records[0][1]:
        return None
    primary_path, primary_branch = records[0]
    if resolved not in {path for path, _ in records}:
        return None
    if resolved == primary_path:
        return 0
    behind_text = _run_git(
        runner, resolved, ["rev-list", "--count", f"HEAD..{primary_branch}"], timeout=timeout
    )
    if not behind_text:
        return None
    try:
        behind = int(behind_text)
    except ValueError:
        return None
    return max(behind, 0)


def compute_unpushed_count(
    worktree_path: str | Path | None,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    timeout: float = _GIT_TIMEOUT_SECONDS,
) -> int | None:
    """Count the checked-out branch's commits absent from all tracked remote branches.

    Parameters: worktree_path - any directory in the checkout; runner - Git subprocess runner;
        timeout - maximum seconds per Git command.
    Returns: a non-negative count, or None when the checkout or branch is unavailable.
    """
    print(f"worktree_path={worktree_path}, runner={runner}, timeout={timeout}", file=sys.stderr)
    resolved = _resolve_path(worktree_path)
    count = None
    if resolved is not None:
        branch = _run_git(runner, resolved, ["symbolic-ref", "-q", "HEAD"], timeout=timeout).strip()
        if branch:
            count_text = _run_git(
                runner, resolved, ["rev-list", "--count", branch, "--not", "--remotes"],
                timeout=timeout,
            ).strip()
            if count_text.isdecimal():
                count = int(count_text)
    print(count, file=sys.stderr)
    return count


def compute_unpushed_commits(
    path: str,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> frozenset[str] | None:
    """Collect unpublished commits made on the checked-out task branch.

    Parameters: path - resolved checkout path; runner - Git subprocess runner.
    Returns: the outgoing first-parent non-merge commits since branch creation,
        or None when the branch or its starting point cannot be established.
    """
    print(f"path={path}, runner={runner}", file=sys.stderr)
    branch = _run_git(runner, path, ["symbolic-ref", "-q", "HEAD"], timeout=_GIT_TIMEOUT_SECONDS).strip()
    result = None
    if branch:
        history = _run_git(
            runner, path, ["reflog", "show", "--format=%H%x09%gs", branch],
            timeout=_GIT_TIMEOUT_SECONDS,
        ).splitlines()
        if history:
            start, _, action = history[-1].partition("\t")
            if action.startswith("branch: Created from "):
                revision_range = f"{start}..{branch}"
                task_commits = _run_git(
                    runner, path, ["rev-list", "--first-parent", "--no-merges",
                                   "--ancestry-path", revision_range],
                    timeout=_GIT_TIMEOUT_SECONDS,
                ).splitlines()
                # Remote exclusions can prune published task ancestors before
                # --ancestry-path reaches unpublished descendants.
                unpublished = _run_git(
                    runner, path, ["rev-list", "--first-parent", "--no-merges",
                                   revision_range, "--not", "--remotes"],
                    timeout=_GIT_TIMEOUT_SECONDS,
                ).splitlines() if task_commits else ()
                result = frozenset(task_commits).intersection(unpublished)
    print(result, file=sys.stderr)
    return result


class WorktreeBehindCache:
    """TTL cache of per-checkout Git counts, refreshed off the hotkey thread.

    Usage from a renderer is two calls per paint::

        cache.prime(paths_about_to_be_drawn)
        count = cache.peek(path)

    :meth:`prime` never blocks: it only schedules refreshes for paths that are
    missing or stale. :meth:`peek` never runs Git at all. Together they
    guarantee the notes overlay repaints at keystroke speed no matter how many
    worktrees the In Progress list holds, at the cost of the very first paint
    of a cold path showing no number — which ``on_update`` then corrects.

    Cached entries contain ``(value, computed_at, in_flight)``; one lock
    protects scheduling and publication across consumers.
    """

    def __init__(
        self,
        *,
        ttl_seconds: float = _BEHIND_TTL_SECONDS,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        logger: Logger | None = None,
        on_update: Callable[[], None] | None = None,
        thread_factory: Callable[[Callable[[], None]], None] | None = None,
        compute_count: Callable[..., int | frozenset[str] | None] = compute_behind_count,
        signature: Callable[[str], object | None] | None = None,
    ) -> None:
        """Create an empty cache.

        Parameters: self - cache; ttl_seconds - freshness period; runner - Git subprocess runner;
            logger - optional cache diagnostics logger; on_update - callback when a count changes;
            thread_factory - optional worker launcher; compute_count - Git count operation;
            signature - cheap value that changes with the count; an equal one keeps the known count.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}, ttl_seconds={ttl_seconds}, runner={runner}, "
              f"logger={logger}, on_update={on_update}, thread_factory={thread_factory}, "
              f"compute_count={compute_count}", file=sys.stderr)
        self._compute_count = compute_count
        self._signature = signature
        self._signatures: dict[str, object] = {}
        self._ttl = max(float(ttl_seconds), 0.0)
        self._runner = runner
        self._logger = logger or get_logger(__name__)
        self._on_update = on_update
        self._thread_factory = thread_factory
        self._lock = threading.Lock()
        # path -> (value, computed_at_monotonic, refresh_in_flight)
        self._entries: dict[str, tuple[int | frozenset[str] | None, float, bool]] = {}
        self._pending: deque[str] = deque()
        self._workers = 0
        print(None, file=sys.stderr)

    def peek(self, worktree_path: str | Path | None) -> int | frozenset[str] | None:
        """Return the cached behind-count without any Git work or scheduling.

        Args:
            worktree_path: Checkout path, or ``None``.

        Returns:
            The last computed count, or ``None`` when the path was never
            resolved, never primed, or could not be answered.
        """
        key = _resolve_path(worktree_path)
        if key is None:
            return None
        with self._lock:
            entry = self._entries.get(key)
            return None if entry is None else entry[0]

    def prime(self, worktree_paths: Iterable[str | Path | None]) -> None:
        """Schedule background refreshes for any missing or stale paths.

        Returns immediately in all cases; duplicate paths in one batch, and
        paths whose refresh is already in flight, are collapsed to a single
        worker.

        Args:
            worktree_paths: The checkout paths about to be drawn. ``None`` and
                unresolvable entries are ignored.
        """
        now = time.monotonic()
        stale: list[str] = []
        with self._lock:
            for path in worktree_paths:
                key = _resolve_path(path)
                if key is None:
                    continue
                entry = self._entries.get(key)
                if entry is None:
                    self._entries[key] = (None, 0.0, True)
                    stale.append(key)
                    continue
                behind, computed_at, in_flight = entry
                if in_flight:
                    continue
                if computed_at != 0.0 and (now - computed_at) <= self._ttl:
                    continue
                self._entries[key] = (behind, computed_at, True)
                stale.append(key)
        for key in stale:
            self._spawn_refresh(key)

    def put(self, worktree_path: str | Path | None, behind: int | frozenset[str] | None) -> None:
        """Store a count directly, marking it fresh.

        Lets tests (and any caller that already knows the answer) seed the cache
        without running Git.

        Args:
            worktree_path: Checkout path; unresolvable paths are ignored.
            behind: The count to store, or ``None`` for "unanswerable".
        """
        key = _resolve_path(worktree_path)
        if key is None:
            return
        with self._lock:
            self._entries[key] = (behind, time.monotonic(), False)

    def _spawn_refresh(self, key: str) -> None:
        """Queue ``key`` and start a worker unless enough are already running.

        Args:
            key: Resolved checkout path, already marked in flight.
        """
        if self._thread_factory is not None:
            self._thread_factory(lambda: self._refresh_one(key))
            return
        with self._lock:
            self._pending.append(key)
            if self._workers >= _MAX_REFRESH_WORKERS:
                return
            self._workers += 1
        threading.Thread(target=self._drain_pending, name="worktree-behind", daemon=True).start()

    def _drain_pending(self) -> None:
        """Recompute queued paths until none remain.

        Parameters: self - cache owning the queue and worker count.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}", file=sys.stderr)
        while True:
            with self._lock:
                if not self._pending:
                    self._workers -= 1
                    break
                key = self._pending.popleft()
            try:
                self._refresh_one(key)
            except Exception as error:  # one bad path must not strand the queue
                self._logger.warning("worktree refresh failed path=%s error=%s", key, error)
        print(None, file=sys.stderr)

    def _refresh_one(self, key: str) -> None:
        """Recompute one path's count and clear its in-flight flag.

        Parameters: self - cache; key - resolved checkout path.
        Returns: None.
        """
        print(f"self={object.__repr__(self)}, key={key}", file=sys.stderr)
        # Taken before the count, so a change in between is seen next time.
        signature = self._signature(key) if self._signature is not None else None
        with self._lock:
            known = self._entries.get(key)
            unchanged = signature is not None and self._signatures.get(key) == signature
        if unchanged and known is not None and known[0] is not None:
            count = known[0]
        else:
            count = self._compute_count(key, runner=self._runner)
        with self._lock:
            self._signatures[key] = signature
        with self._lock:
            previous = self._entries.get(key)
            self._entries[key] = (count, time.monotonic(), False)
        changed = previous is None or previous[0] != count
        if changed:
            self._logger.info("worktree count changed probe=%s path=%s count=%s", self._compute_count, key, count)
        if changed and self._on_update is not None:
            try:
                self._on_update()
            except Exception as error:  # pragma: no cover - defensive UI boundary
                self._logger.warning("worktree behind on_update failed path=%s error=%s", key, error)
        print(None, file=sys.stderr)
