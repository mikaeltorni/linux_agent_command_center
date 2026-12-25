"""Tests for per-worktree "commits behind the primary branch" counts and badges.

Uses real Git repositories (like ``test_project_worktrees``) so the behind math
is verified against Git's own answer rather than a hand-written porcelain
fixture, and drives :class:`WorktreeBehindCache` with an inline thread factory
so scheduling is deterministic.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from worktree_behind import WorktreeBehindCache, compute_behind_count, compute_unpushed_commits
from test_standalone_install_common import installed_tracker_modules



def _git(cwd: Path, *args: str) -> str:
    """Run a real git command in ``cwd`` and return stripped stdout."""
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    """Create a real git repo with one base commit on its default branch."""
    repo = tmp_path / "main"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("base\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "base")
    return repo


def _add_worktree(repo: Path, name: str) -> Path:
    """Add a linked worktree on a new branch cut from the current primary tip."""
    wt = repo.parent / name
    _git(repo, "worktree", "add", "-b", f"feat/{name.replace(chr(32), chr(45))}", str(wt))
    return wt


def _commit(checkout: Path, name: str) -> None:
    """Add one commit to ``checkout``."""
    (checkout / f"{name}.txt").write_text("x\n")
    _git(checkout, "add", "-A")
    _git(checkout, "commit", "-m", name)


# --- compute_behind_count ---


def test_behind_none_for_missing_or_blank_path():
    assert compute_behind_count(None) is None
    assert compute_behind_count("") is None
    assert compute_behind_count("   ") is None


def test_behind_none_for_non_repo(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert compute_behind_count(plain) is None


def test_behind_zero_for_fresh_worktree(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "fresh")
    assert compute_behind_count(wt) == 0


def test_behind_counts_primary_commits_the_worktree_lacks(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "lagging")
    for index in range(3):
        _commit(repo, f"primary-{index}")
    assert compute_behind_count(wt) == 3


def test_behind_ignores_the_worktrees_own_commits(tmp_path):
    """Being *ahead* does not affect lag; only missing commits count."""
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "busy")
    for index in range(5):
        _commit(wt, f"branch-{index}")
    assert compute_behind_count(wt) == 0
    _commit(repo, "primary-0")
    assert compute_behind_count(wt) == 1


def test_behind_zero_for_the_main_checkout_itself(tmp_path):
    repo = _init_repo(tmp_path)
    _add_worktree(repo, "other")
    _commit(repo, "primary-0")
    assert compute_behind_count(repo) == 0


def test_behind_none_when_main_checkout_is_detached(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "linked")
    _git(repo, "checkout", "--detach")
    assert compute_behind_count(wt) is None


def test_behind_none_when_git_fails(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "boom")

    def runner(*_args, **_kwargs):
        raise subprocess.SubprocessError("nope")

    assert compute_behind_count(wt, runner=runner) is None


# --- WorktreeBehindCache ---


def _inline_cache(**kwargs) -> WorktreeBehindCache:
    """Return a cache whose background refreshes run inline on ``prime``."""
    kwargs.setdefault("thread_factory", lambda target: target())
    return WorktreeBehindCache(**kwargs)


def test_cache_peek_is_empty_before_prime(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "cold")
    _commit(repo, "primary-0")
    cache = _inline_cache()
    assert cache.peek(wt) is None


def test_cache_prime_then_peek_returns_the_count(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "warm")
    _commit(repo, "primary-0")
    _commit(repo, "primary-1")
    cache = _inline_cache()
    cache.prime([wt, None, "", wt])
    assert cache.peek(wt) == 2


def test_cache_serves_fresh_entries_without_recomputing(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "sticky")
    _commit(repo, "primary-0")
    calls: list[list[str]] = []
    real_run = subprocess.run

    def counting_runner(args, **kwargs):
        calls.append(list(args))
        return real_run(args, **kwargs)

    cache = _inline_cache(runner=counting_runner)
    cache.prime([wt])
    first = len(calls)
    assert first > 0
    cache.prime([wt])
    assert len(calls) == first
    assert cache.peek(wt) == 1


def test_cache_recomputes_once_the_ttl_expires(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "moving")
    cache = _inline_cache()
    cache.prime([wt])
    assert cache.peek(wt) == 0
    _commit(repo, "primary-0")
    cache.prime([wt])  # still fresh: no recompute, the badge lags by up to a TTL
    assert cache.peek(wt) == 0
    expiring = _inline_cache(ttl_seconds=0.0)
    expiring.prime([wt])
    expiring.prime([wt])
    assert expiring.peek(wt) == 1


def test_cache_put_seeds_a_value_without_git(tmp_path):
    cache = _inline_cache()
    cache.put(tmp_path / "anywhere", 7)
    assert cache.peek(tmp_path / "anywhere") == 7


def test_cache_on_update_fires_only_when_the_count_changes(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "notify")
    updates: list[int] = []
    cache = _inline_cache(ttl_seconds=0.0, on_update=lambda: updates.append(1))
    cache.prime([wt])
    assert len(updates) == 1  # None -> 0
    cache.prime([wt])
    assert len(updates) == 1  # unchanged: no repaint
    _commit(repo, "primary-0")
    cache.prime([wt])
    assert len(updates) == 2


def test_cache_on_update_failure_is_swallowed(tmp_path):
    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "raising")

    def boom() -> None:
        raise RuntimeError("overlay gone")

    cache = _inline_cache(on_update=boom)
    cache.prime([wt])
    assert cache.peek(wt) == 0




def test_cache_prime_schedules_without_running_git(tmp_path):
    workers = []
    def forbidden(*args, **kwargs):
        raise AssertionError("Git ran on caller thread")
    cache = WorktreeBehindCache(runner=forbidden, thread_factory=workers.append)
    cache.prime([tmp_path, tmp_path])
    cache.prime([tmp_path])
    assert len(workers) == 1
    assert cache.peek(tmp_path) is None


def test_both_installers_ship_shared_behind_module() -> None:
    """The shared installer deploys the behind-count module.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    assert {"worktree_behind.py"} <= installed_tracker_modules()
    print(None)


def test_behind_supports_main_branch_spaces_and_merge(tmp_path):
    repo = _init_repo(tmp_path)
    _git(repo, "branch", "-m", "main")
    wt = _add_worktree(repo, "task with spaces")
    _commit(repo, "primary")
    assert compute_behind_count(wt) == 1
    _git(wt, "merge", "--no-edit", "main")
    assert compute_behind_count(wt) == 0


def test_behind_timeout_is_unknown(tmp_path):
    def runner(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)
    assert compute_behind_count(tmp_path, runner=runner) is None


def test_unpushed_count_follows_checkout_and_remote_tracking_refs(tmp_path):
    """Count unpublished commits on the checked-out branch using local Git.

    Parameters: tmp_path - isolated Git fixture directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from worktree_behind import compute_unpushed_count

    repo = _init_repo(tmp_path)
    wt = _add_worktree(repo, "unpublished")
    assert compute_unpushed_count(wt) == 1
    remote = tmp_path / "remote.git"
    _git(repo, "init", "--bare", str(remote))
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "origin", "HEAD:refs/heads/main")
    assert compute_unpushed_count(wt) == 0

    _commit(repo, "primary-only")
    _commit(wt, "one")
    _commit(wt, "two")
    assert compute_unpushed_count(wt) == 2
    cache = _inline_cache(compute_count=compute_unpushed_count)
    cache.prime([wt])
    assert cache.peek(wt) == 2
    assert compute_unpushed_count(repo) == 1

    _git(wt, "push", "origin", "HEAD~1:refs/heads/shared")
    assert compute_unpushed_count(wt) == 1
    _git(wt, "push", "-u", "origin", "HEAD:refs/heads/unpublished")
    assert compute_unpushed_count(wt) == 0
    _git(wt, "checkout", "--detach")
    assert compute_unpushed_count(wt) is None
    assert compute_unpushed_count(None) is None
    assert compute_unpushed_count(tmp_path) is None
    print(None)


def test_review_commits_exclude_inherited_and_synced_primary_history(tmp_path):
    """Count the linked branch's own outgoing commits through local delivery.

    Parameters: tmp_path - isolated directory for a local Git repository.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo = _init_repo(tmp_path)
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    primary = _git(repo, "branch", "--show-current")
    _commit(repo, "inherited")
    wt = _add_worktree(repo, "review")
    assert compute_unpushed_commits(str(wt)) == frozenset()

    _commit(wt, "review-change")
    change = _git(wt, "rev-parse", "HEAD")
    _commit(repo, "synced")
    _git(wt, "merge", "--no-edit", primary)
    assert compute_unpushed_commits(str(wt)) == frozenset({change})

    _git(repo, "merge", "--no-ff", "--no-edit", "feat/review")
    assert compute_unpushed_commits(str(wt)) == frozenset({change})
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert compute_unpushed_commits(str(wt)) == frozenset()
    print(None)


def test_titlebar_counts_remaining_commits_after_partial_publication(tmp_path, monkeypatch):
    """Keep the task's remaining commits visible when Git already published the earlier part.

    Parameters: tmp_path - isolated Git checkout; monkeypatch - replacement for the publisher's caches.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}, monkeypatch={monkeypatch}")
    from datetime import datetime, timezone

    import agent_status_publisher as publisher
    from agent_activity_age import activity_ages_for_entries
    from kitty_outline import build_frame_age_line

    repo = _init_repo(tmp_path)
    primary = _git(repo, "branch", "--show-current")
    remote = f"refs/remotes/origin/{primary}"
    wt = _add_worktree(repo, "partial")
    _commit(wt, "published-first")
    _git(repo, "merge", "--no-ff", "--no-edit", "feat/partial")
    _git(repo, "update-ref", remote, "HEAD")
    _commit(wt, "outgoing-one")
    _commit(wt, "outgoing-two")
    _commit(repo, "unrelated-primary")
    _git(wt, "merge", "--no-edit", primary)
    monkeypatch.setattr(publisher, "_worktree_behind_cache", _inline_cache())

    for expected in (2, 0):
        monkeypatch.setattr(
            publisher, "_review_commits_cache", _inline_cache(compute_count=compute_unpushed_commits),
        )
        now = datetime.now(timezone.utc)
        entry = publisher.AgentStatusEntry(
            key="partial", phase="DONE", tmux_name="acc-partial", last_activity_at=now,
            project_path=str(repo), worktree_path=str(wt), review_worktrees=(str(wt),),
        )
        row, = publisher.worktree_annotated_rows([entry], now=now)
        banner = activity_ages_for_entries([row])["acc-partial"]
        assert row["worktree_unpushed"] == expected
        if expected:
            assert banner.text(now.timestamp()).startswith("↑2 · ")
            assert build_frame_age_line("acc-partial", banner).endswith(" ago 0 - 2")
            _git(repo, "update-ref", remote, _git(wt, "rev-parse", "HEAD"))
        else:
            assert "↑" not in banner.text(now.timestamp())
    print(None)


def test_unchanged_refs_keep_the_known_commits_without_git(tmp_path: Path) -> None:
    """Check every kind of ref change is seen and an unchanged checkout is not probed.

    Parameters: tmp_path - isolated directory for Git repositories.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    from checkout_signature import checkout_signature
    from worktree_behind import compute_unpushed_commits

    repo = _init_repo(tmp_path)
    remote = tmp_path / "remote.git"
    _git(repo, "init", "--bare", str(remote))
    _git(repo, "remote", "add", "origin", str(remote))
    tree = _add_worktree(repo, "watched")
    probes: list[str] = []

    def compute(path: str, **options: object) -> frozenset[str] | None:
        """Count one probe and ask Git.

        Parameters: path - checkout; options - Git runner.
        Returns: unpublished commits.
        """
        print(f"path={path} options={options}")
        probes.append(path)
        result = compute_unpushed_commits(path, **options)
        print(result)
        return result

    cache = _inline_cache(ttl_seconds=0, compute_count=compute, signature=checkout_signature)

    def refreshed() -> tuple[int, int]:
        """Refresh the cache twice, as two status ticks would.

        Parameters: none.
        Returns: number of unpublished commits and of Git probes used.
        """
        print("parameters=none")
        probes.clear()
        cache.prime([str(tree)])
        cache.prime([str(tree)])
        assert cache.peek(str(tree)) == compute_unpushed_commits(str(tree))
        result = (len(cache.peek(str(tree))), len(probes))
        print(result)
        return result

    assert refreshed() == (0, 1)
    assert refreshed() == (0, 0)
    _commit(tree, "one")
    assert refreshed() == (1, 1)
    _git(tree, "push", "-q", "origin", "HEAD:refs/heads/shared")
    assert refreshed() == (0, 1)
    _commit(tree, "two")
    _git(repo, "pack-refs", "--all")
    assert refreshed() == (1, 1)
    _git(tree, "commit", "--amend", "-q", "-m", "renamed")
    assert refreshed() == (1, 1)
    _git(tree, "checkout", "-q", "-b", "other")
    assert refreshed()[1] == 1
    _git(tree, "checkout", "-q", "--detach")
    assert checkout_signature(str(tree)) is None
    assert checkout_signature(str(tmp_path / "missing")) is None
    print(None)
