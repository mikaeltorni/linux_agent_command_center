"""test_session_worktree checks: vibe scenarios (split from tests/test_session_worktree.py)."""

from __future__ import annotations
import json
import subprocess
from pathlib import Path
import pytest
import session_worktree
import tracker_sessions

from test_session_worktree_common import (
    _add_worktree,
    _codex_apply_patch_record,
    _codex_exec_command_record,
    _codex_exec_output_record,
    _codex_title_entry,
    _git,
    _grok_tool_call,
    _nested_instance_worktree,
    _other_repo_with_worktree,
    _repo_with_worktree,
    _write_antigravity_transcript,
    _write_codex_rollout,
    _write_codex_workdir_rollout,
    _write_vibe_transcripts,
)


def test_latest_worktree_for_kind_vibe_scans_journal_and_chunks(tmp_path, monkeypatch):
    """Vibe journal tool calls and chunk tool_call parts select the linked worktree.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-session-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    assert session_worktree.latest_worktree_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == str(worktree.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == [str(worktree.resolve())]
    print(None)


def test_latest_worktree_for_kind_vibe_falls_back_to_main_checkout(tmp_path, monkeypatch):
    """A Vibe session without worktree evidence keeps the launch checkout.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, _worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-session-plain"
    root = vibe_home / "logs" / "session" / "unified" / session_id / "journal"
    root.mkdir(parents=True)
    (root / "0000000000000001.jsonl").write_text(
        json.dumps(
            {
                "type": "action_request",
                "payload": {
                    "kind": "tool",
                    "request": {
                        "call": {
                            "name": "file_system.bash",
                            "type": "function",
                            "arguments": {"command": f"cd {repo} && git status --short"},
                        }
                    },
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    assert session_worktree.latest_worktree_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "vibe", session_id, str(repo), str(vibe_home)
    ) == []
    print(None)


def test_vibe_session_window_title_uses_linked_worktree(tmp_path, monkeypatch):
    """A vibe session title shows its transcript worktree instead of ``no worktree``.

    Parameters: tmp_path - isolated repo and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path}")
    repo, worktree = _repo_with_worktree(tmp_path)
    vibe_home = tmp_path / "vibe"
    session_id = "vibe-title-1"
    _write_vibe_transcripts(vibe_home, session_id, worktree, repo)
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    title = tracker_sessions.session_window_title(
        {
            "id": session_id,
            "kind": "vibe",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "summary": "Write random code",
            "launch_env": {"CODEX_HOME": str(vibe_home)},
        }
    )
    assert worktree.name in title
    assert "no worktree" not in title
    print(title)


def _write_vibe_child_session(
    vibe_home: Path,
    child_id: str,
    parent_id: str,
    worktree: Path,
    *,
    trailing_noise_bytes: int = 0,
) -> None:
    """Create a Vibe child-* subagent session with projection parent metadata and tool evidence.

    Parameters: vibe_home - isolated Vibe home; child_id - child directory name;
        parent_id - owning parent session id; worktree - target linked worktree;
        trailing_noise_bytes - optional padding after tool call to verify cold scans.
    Returns: None.
    """
    print(
        f"vibe_home={vibe_home} child_id={child_id} parent_id={parent_id} "
        f"worktree={worktree} trailing_noise_bytes={trailing_noise_bytes}"
    )
    root = vibe_home / "logs" / "session" / "unified" / child_id
    gen_dir = root / "generations" / "0000000000000001"
    journal_dir = root / "journal"
    gen_dir.mkdir(parents=True)
    journal_dir.mkdir(parents=True)
    (root / "CURRENT").write_text(
        json.dumps({"session_id": child_id, "generation": "0000000000000001"}),
        encoding="utf-8",
    )
    (gen_dir / "projection-state.json").write_text(
        json.dumps({
            "snapshot": {
                "session": {
                    "id": child_id,
                    "parentSessionId": parent_id,
                    "rootSessionId": parent_id,
                }
            }
        }),
        encoding="utf-8",
    )
    records = [
        json.dumps({
            "type": "action_request",
            "payload": {
                "kind": "tool",
                "request": {
                    "call": {
                        "name": "file_system.bash",
                        "type": "function",
                        "arguments": {"command": f"git -C {worktree} status --short"},
                    }
                },
            },
        }),
    ]
    if trailing_noise_bytes > 0:
        records.append(json.dumps({"type": "note", "payload": {"text": "x" * trailing_noise_bytes}}))
    (journal_dir / "0000000000000001.jsonl").write_text("\n".join(records) + "\n", encoding="utf-8")
    print(None)


def test_vibe_linked_worktrees_include_child_subagent_sessions(tmp_path, monkeypatch):
    """Linked worktree discovery includes Vibe child-* subagents and cold-scans newly spawned children.

    Parameters: tmp_path - isolated repos and Vibe home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, parent_wt = _repo_with_worktree(tmp_path)
    other_repo, child_wt = _other_repo_with_worktree(tmp_path, "sibling_one")
    late_wt = _add_worktree(other_repo, "sibling_two")
    foreign_wt = _add_worktree(other_repo, "sibling_foreign")
    vibe_home = tmp_path / "vibe"
    parent_id = "fc7be0e3-0a5d-da04-0f09-da9adc15fa8c"
    _write_vibe_transcripts(vibe_home, parent_id, parent_wt, repo)
    _write_vibe_child_session(vibe_home, "child-111111111111111111111111", parent_id, child_wt)
    _write_vibe_child_session(
        vibe_home, "child-999999999999999999999999", "00000000-0000-0000-0000-000000000000", foreign_wt,
    )
    monkeypatch.setenv("VIBE_HOME", str(vibe_home))

    first_roots = session_worktree.linked_worktrees_for_kind("vibe", parent_id, str(repo), str(vibe_home))
    assert first_roots == sorted([str(parent_wt.resolve()), str(child_wt.resolve())])

    # A second child spawned after the parent's initial scan still gets a full cold scan.
    _write_vibe_child_session(
        vibe_home, "child-222222222222222222222222", parent_id, late_wt, trailing_noise_bytes=300_000,
    )
    second_roots = session_worktree.linked_worktrees_for_kind("vibe", parent_id, str(repo), str(vibe_home))
    assert second_roots == sorted([str(parent_wt.resolve()), str(child_wt.resolve()), str(late_wt.resolve())])
    print(None)
