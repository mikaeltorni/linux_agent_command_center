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
    """Check cached tails follow appends and same-size rewrites, in last-use order.

    Parameters: tmp_path - temporary directory.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    rollout = tmp_path / "rollout.jsonl"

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

    def last() -> str:
        """Read the most recently named path.

        Parameters: none.
        Returns: last path of the rollout tail.
        """
        print("parameters=none")
        result = list(worktree._rollout_workdirs([rollout], tail_only=True))[-1]
        print(result)
        return result

    rollout.write_text(line("/work/a") + line("/work/b") + line("/work/a"), encoding="utf-8")
    assert last() == "/work/a"
    assert last() == "/work/a"
    with rollout.open("a", encoding="utf-8") as stream:
        stream.write(line("/work/b"))
    assert last() == "/work/b"
    replacement = tmp_path / "new"
    replacement.write_text(rollout.read_text(encoding="utf-8").replace("/work/b", "/work/c"), encoding="utf-8")
    os.replace(replacement, rollout)
    assert last() == "/work/c"
    rollout.unlink()
    assert list(worktree._rollout_workdirs([rollout], tail_only=True)) == []
    print(None)
