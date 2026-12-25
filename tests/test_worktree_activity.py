"""Tests for the file-change times behind the terminal age label, on real repositories."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

import agent_status_publisher as publisher

COMMITTED = 1_700_000_000


def _git(root: Path, *arguments: str) -> None:
    """Run Git with a fixed identity and commit time.

    Parameters: root - repository; arguments - Git arguments.
    Returns: None.
    """
    print(f"root={root}, arguments={arguments}", file=sys.stderr)
    stamp = f"{COMMITTED} +0000"
    environment = {**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", *identity, *arguments], cwd=root, env=environment, check=True, capture_output=True)
    print(None, file=sys.stderr)


def _touch(path: Path, mtime: int) -> None:
    """Write a file with an exact modification time.

    Parameters: path - file; mtime - epoch seconds.
    Returns: None.
    """
    print(f"path={path}, mtime={mtime}", file=sys.stderr)
    path.write_text(str(mtime), encoding="utf-8")
    os.utime(path, (mtime, mtime))
    print(None, file=sys.stderr)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a clean repository with one commit, probed without a cache.

    Parameters: tmp_path - test folder; monkeypatch - pytest patcher.
    Returns: the repository.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setenv("ACC_WORKTREE_CHANGE_TTL_SECONDS", "0")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _touch(root / "a.txt", COMMITTED + 900)
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "first")
    print(root, file=sys.stderr)
    return root


def _changed(path: object) -> int:
    """Read the change time of one checkout.

    Parameters: path - checkout.
    Returns: epoch seconds.
    """
    print(f"path={path}", file=sys.stderr)
    result = publisher.newest_change_epochs([path])[str(path)]
    print(result, file=sys.stderr)
    return result


def test_change_time_follows_commit_then_dirty_files(repo: Path) -> None:
    """A clean checkout reports its commit; the newest dirty file wins after that.

    Parameters: repo - clean repository.
    Returns: None.
    """
    print(f"repo={repo}", file=sys.stderr)
    assert _changed(repo) == COMMITTED
    _touch(repo / "a.txt", COMMITTED + 500)
    _touch(repo / "new file.txt", COMMITTED + 300)
    assert _changed(repo) == COMMITTED + 500
    _touch(repo / os.fsdecode(b"caf\xe9"), COMMITTED + 700)
    assert _changed(repo) == COMMITTED + 700
    print(None, file=sys.stderr)


def test_probe_leaves_the_index_alone(repo: Path) -> None:
    """The probe never rewrites the index that a running Git command may use.

    Parameters: repo - clean repository.
    Returns: None.
    """
    print(f"repo={repo}", file=sys.stderr)
    os.utime(repo / "a.txt", (COMMITTED + 50, COMMITTED + 50))
    index = repo / ".git" / "index"
    before = (index.stat().st_ino, index.stat().st_mtime_ns)
    _changed(repo)
    assert (index.stat().st_ino, index.stat().st_mtime_ns) == before
    print(None, file=sys.stderr)


def test_folder_missing_path_and_blank(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain folder uses its own time, a missing one is unknown and blanks are ignored.

    Parameters: tmp_path - test folder; monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setenv("ACC_WORKTREE_CHANGE_TTL_SECONDS", "0")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    os.utime(tmp_path, (COMMITTED + 321, COMMITTED + 321))
    gone = str(tmp_path / "gone")
    found = publisher.newest_change_epochs([str(tmp_path), "", " ", None, gone, str(tmp_path)])
    assert found == {str(tmp_path): COMMITTED + 321, gone: 0}
    print(None, file=sys.stderr)


def test_answers_are_reused_within_the_ttl(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A recent answer is reused until its lifetime ends.

    Parameters: repo - clean repository; monkeypatch - pytest patcher.
    Returns: None.
    """
    print(f"repo={repo}, monkeypatch={monkeypatch}", file=sys.stderr)
    monkeypatch.setenv("ACC_WORKTREE_CHANGE_TTL_SECONDS", "600")
    assert _changed(repo) == COMMITTED
    _touch(repo / "a.txt", COMMITTED + 500)
    assert _changed(repo) == COMMITTED
    monkeypatch.setenv("ACC_WORKTREE_CHANGE_TTL_SECONDS", "0")
    assert _changed(repo) == COMMITTED + 500
    print(None, file=sys.stderr)
