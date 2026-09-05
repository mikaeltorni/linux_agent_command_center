"""Tests for the worktree file-change probe behind the terminal age label."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import worktree_activity as W


class _FakeGit:
    """Record git invocations and replay canned stdout per subcommand."""

    def __init__(self, *, status: str = "", head: str = "", returncode: int = 0) -> None:
        self.status = status
        self.head = head
        self.returncode = returncode
        self.calls: list[list[str]] = []

    def __call__(self, argv, **_kwargs):
        """Return the canned result for one recorded git command."""
        self.calls.append(list(argv))
        stdout = self.status if "status" in argv else self.head
        return SimpleNamespace(returncode=self.returncode, stdout=stdout, stderr="")


def _touch(path: Path, name: str, mtime: int) -> None:
    """Create ``name`` under ``path`` with an exact modification time."""
    target = path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x", encoding="utf-8")
    import os

    os.utime(target, (mtime, mtime))


def test_parse_status_paths_reads_nul_separated_records():
    """Porcelain records yield their paths in git's order."""
    payload = " M src/app.py\0?? notes.txt\0"
    assert W.parse_status_paths(payload) == ["src/app.py", "notes.txt"]


def test_parse_status_paths_skips_the_rename_source_field():
    """A rename's original path must not be read as another status record."""
    payload = "R  new.py\0old.py\0 M other.py\0"
    assert W.parse_status_paths(payload) == ["new.py", "other.py"]


def test_parse_status_paths_is_bounded():
    """A worktree full of untracked files cannot explode into mass stat calls."""
    payload = "".join(f"?? f{i}\0" for i in range(50))
    assert len(W.parse_status_paths(payload, limit=10)) == 10


def test_newest_change_uses_the_newest_dirty_file(tmp_path: Path):
    """An in-flight edit dates the worktree, beating an older commit."""
    _touch(tmp_path, "src/app.py", 1_700_000_500)
    _touch(tmp_path, "notes.txt", 1_700_000_900)
    git = _FakeGit(status=" M src/app.py\0?? notes.txt\0", head="1700000000\n")

    assert (
        W.newest_change_epoch(tmp_path, run=git, cache={}, ttl=0) == 1_700_000_900
    )


def test_newest_change_falls_back_to_the_head_commit_on_a_clean_tree(tmp_path: Path):
    """A committed, clean worktree still reports when its work landed."""
    git = _FakeGit(status="", head="1700000000\n")

    assert W.newest_change_epoch(tmp_path, run=git, cache={}, ttl=0) == 1_700_000_000


def test_probe_never_writes_the_index_of_a_busy_repository(tmp_path: Path):
    """Every git call is read-only so a user's concurrent git is undisturbed."""
    git = _FakeGit(status="", head="1700000000\n")

    W.newest_change_epoch(tmp_path, run=git, cache={}, ttl=0)

    assert git.calls
    for call in git.calls:
        assert call[:2] == ["git", "--no-optional-locks"]
        assert call[2:4] == ["-C", str(tmp_path)]


def test_non_git_directory_falls_back_to_its_own_mtime(tmp_path: Path):
    """A plain project directory still ages by its own modification time."""
    import os

    os.utime(tmp_path, (1_700_000_321, 1_700_000_321))
    git = _FakeGit(returncode=128)

    assert W.newest_change_epoch(tmp_path, run=git, cache={}, ttl=0) == 1_700_000_321


def test_missing_worktree_reports_no_instant(tmp_path: Path):
    """A deleted worktree yields 0 so callers omit the label instead of guessing."""
    git = _FakeGit(status="", head="1700000000\n")

    assert W.newest_change_epoch(tmp_path / "gone", run=git, cache={}, ttl=0) == 0
    assert git.calls == []


def test_blank_path_is_never_probed():
    """Sessions without a project path cost no subprocess at all."""
    git = _FakeGit()

    assert W.newest_change_epoch("", run=git, cache={}, ttl=0) == 0
    assert W.newest_change_epoch(None, run=git, cache={}, ttl=0) == 0
    assert git.calls == []


def test_cache_keeps_fast_monitor_ticks_from_forking_git(tmp_path: Path):
    """Repeat probes inside the TTL reuse the previous answer."""
    git = _FakeGit(status="", head="1700000000\n")
    cache: dict[str, tuple[float, int]] = {}

    first = W.newest_change_epoch(tmp_path, run=git, cache=cache, ttl=15, now=100.0)
    calls_after_first = len(git.calls)
    cached = W.newest_change_epoch(tmp_path, run=git, cache=cache, ttl=15, now=110.0)
    assert cached == first
    assert len(git.calls) == calls_after_first

    W.newest_change_epoch(tmp_path, run=git, cache=cache, ttl=15, now=130.0)
    assert len(git.calls) > calls_after_first


def test_git_timeout_is_survived(tmp_path: Path):
    """A hung repository degrades to the directory mtime, never an exception."""
    import os

    os.utime(tmp_path, (1_700_000_777, 1_700_000_777))

    def _hang(argv, **_kwargs):
        raise subprocess.TimeoutExpired(argv, W.GIT_TIMEOUT_SECONDS)

    assert (
        W.newest_change_epoch(tmp_path, run=_hang, cache={}, ttl=0) == 1_700_000_777
    )


def test_batch_probe_visits_each_worktree_once(tmp_path: Path):
    """Two sessions sharing a worktree share one probe."""
    git = _FakeGit(status="", head="1700000000\n")
    cache: dict[str, tuple[float, int]] = {}

    result = W.newest_change_epochs(
        [str(tmp_path), str(tmp_path), "", None], run=git, cache=cache, ttl=15
    )

    assert result == {str(tmp_path): 1_700_000_000}
    assert len(git.calls) == 2  # status + log, once


def test_cache_ttl_is_configurable_and_fails_safe():
    """Operators can retune the probe cadence; junk falls back to the default."""
    assert W.cache_ttl_seconds({}) == W.DEFAULT_CACHE_TTL_SECONDS
    assert W.cache_ttl_seconds({"ACC_WORKTREE_CHANGE_TTL_SECONDS": "3"}) == 3.0
    assert W.cache_ttl_seconds({"ACC_WORKTREE_CHANGE_TTL_SECONDS": "-2"}) == 0.0
    assert (
        W.cache_ttl_seconds({"ACC_WORKTREE_CHANGE_TTL_SECONDS": "soon"})
        == W.DEFAULT_CACHE_TTL_SECONDS
    )
