"""Shared lookups end with a pass, and cached transcript reads follow the file."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import session_worktree as worktree  # noqa: E402
from scan_pass import once_per_pass, scan_pass  # noqa: E402


def _linked(root: Path, name: str) -> Path:
    """Create a minimal linked worktree.

    Parameters: root - parent directory; name - worktree name.
    Returns: worktree directory.
    """
    print(f"root={root} name={name}")
    gitdir = root / "main" / ".git" / "worktrees" / name
    gitdir.mkdir(parents=True)
    tree = root / name
    (tree / "src").mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    print(tree)
    return tree


def test_answers_are_shared_only_inside_a_pass() -> None:
    """Check reuse, nesting, list copies and expiry.

    Parameters: none.
    Returns: None.
    """
    print("parameters=none")
    calls: list[str] = []

    @once_per_pass(lambda name: name)
    def lookup(name: str) -> list[str]:
        """Record one lookup.

        Parameters: name - looked-up name.
        Returns: one-item list.
        """
        print(f"name={name}")
        calls.append(name)
        print([name])
        return [name]

    lookup("a")
    lookup("a")
    assert calls == ["a", "a"]
    with scan_pass():
        lookup("a").append("changed by caller")
        with scan_pass():
            assert lookup("a") == ["a"]
        assert lookup("a") == ["a"]
        assert lookup("b") == ["b"]
    assert calls == ["a", "a", "a", "b"]
    lookup("a")
    assert calls[-1] == "a" and len(calls) == 5
    print(None)


def test_linked_root_covers_missing_files_and_primary_checkouts(tmp_path: Path) -> None:
    """Check each kind of path inside one pass, and a new worktree in the next.

    Parameters: tmp_path - temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    tree = _linked(tmp_path, "one")
    module = tree / "vendor"
    module.mkdir()
    (tmp_path / "main/.git/modules/vendor").mkdir(parents=True)
    (module / ".git").write_text("gitdir: ../../main/.git/modules/vendor\n", encoding="utf-8")
    with scan_pass():
        assert worktree.linked_worktree_root(tree / "src" / "missing" / "new.py") == str(tree.resolve())
        assert worktree.linked_worktree_root(tree) == str(tree.resolve())
        assert worktree.linked_worktree_root(module) == ""
        assert worktree.linked_worktree_root(tmp_path / "main") == ""
        assert worktree.linked_worktree_root(tmp_path / "two" / "src") == ""
    other = _linked(tmp_path, "two")
    with scan_pass():
        assert worktree.linked_worktree_root(other / "src") == str(other.resolve())
    print(None)


def test_rollout_tail_is_reread_after_append_and_replacement(tmp_path: Path) -> None:
    """Follow a rollout through appends, a same-size replacement and its deletion.

    Parameters: tmp_path - temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    first, second, third = (str(_linked(tmp_path, name).resolve()) for name in ("one", "two", "six"))
    rollout = tmp_path / "codex/sessions/2026/rollout-sid.jsonl"
    rollout.parent.mkdir(parents=True)

    def line(path: str) -> str:
        """Build one tool-call record.

        Parameters: path - working directory named by the call.
        Returns: JSON line.
        """
        print(f"path={path}")
        result = json.dumps({"type": "response_item", "payload": {
            "type": "custom_tool_call", "name": "exec", "input": json.dumps({"workdir": path})}}) + "\n"
        print(result)
        return result

    def latest() -> str:
        """Look the session up again.

        Parameters: none.
        Returns: its current worktree.
        """
        print("parameters=none")
        result = worktree.latest_worktree_for_kind("codex", "sid", str(tmp_path), str(tmp_path / "codex"))
        print(result)
        return result

    rollout.write_text(line(first) + line(second) + line(first), encoding="utf-8")
    assert [latest() for _ in range(3)] == [first] * 3
    with rollout.open("a", encoding="utf-8") as stream:
        stream.write(line(second))
    assert latest() == second
    replacement = tmp_path / "new"
    replacement.write_text(rollout.read_text(encoding="utf-8").replace(second, third), encoding="utf-8")
    assert replacement.stat().st_size == rollout.stat().st_size
    os.replace(replacement, rollout)
    assert latest() == third
    rollout.unlink()
    assert latest() == third
    print(None)
