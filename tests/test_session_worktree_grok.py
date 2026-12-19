"""test_session_worktree checks: grok scenarios (split from tests/test_session_worktree.py)."""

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


def test_grok_subagent_runtime_id_climbs_to_parent_worktree(tmp_path, monkeypatch):
    """ACC often binds a plan-writer subagent id; parent goal holds real worktree tools.

    Live Grok /goal launches bind ``runtime_session_id`` to a short-lived
    subagent while the implementer parent session owns linked-worktree tool
    activity. Resolution must climb to that parent so titles show the worktree
    basename instead of ``no worktree``.
    """
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    parent_id = "parent-goal-session"
    subagent_id = "plan-writer-subagent"
    launch = grok_home / "sessions" / "launch-dir"
    parent_dir = launch / parent_id
    sub_dir = launch / subagent_id
    parent_dir.mkdir(parents=True)
    sub_dir.mkdir(parents=True)
    # Grok stores subagent metadata under the parent session.
    meta_dir = parent_dir / "subagents" / subagent_id
    meta_dir.mkdir(parents=True)
    (meta_dir / "meta.json").write_text(
        json.dumps(
            {
                "subagent_id": subagent_id,
                "parent_session_id": parent_id,
                "child_session_id": subagent_id,
                "subagent_type": "general-purpose",
                "description": "goal plan writer",
            }
        ),
        encoding="utf-8",
    )
    # Subagent has no linked-worktree tool targets (or only noise).
    (sub_dir / "updates.jsonl").write_text(
        json.dumps(_grok_tool_call(subagent_id, {"command": f"ls {repo}"})) + "\n",
        encoding="utf-8",
    )
    # Parent implementer repeatedly targets the linked worktree.
    parent_records = [
        _grok_tool_call(parent_id, {"target_file": f"{worktree}/src/a.py"}),
        _grok_tool_call(parent_id, {"command": f"cd {worktree} && git status"}),
        _grok_tool_call(parent_id, {"target_file": f"{worktree}/src/b.py"}),
    ]
    (parent_dir / "updates.jsonl").write_text(
        "\n".join(json.dumps(record) for record in parent_records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))

    assert session_worktree.latest_worktree_for_kind(
        "grok", subagent_id, str(repo)
    ) == str(worktree.resolve())


def test_grok_subagent_title_uses_parent_worktree_basename(tmp_path, monkeypatch):
    """Title composition must surface the parent worktree for a subagent runtime id."""
    repo, worktree = _repo_with_worktree(tmp_path)
    grok_home = tmp_path / "grok"
    parent_id = "title-parent-goal"
    subagent_id = "title-subagent-runtime"
    launch = grok_home / "sessions" / "launch-dir"
    parent_dir = launch / parent_id
    sub_dir = launch / subagent_id
    parent_dir.mkdir(parents=True)
    sub_dir.mkdir(parents=True)
    meta_dir = parent_dir / "subagents" / subagent_id
    meta_dir.mkdir(parents=True)
    (meta_dir / "meta.json").write_text(
        json.dumps({"parent_session_id": parent_id, "child_session_id": subagent_id}),
        encoding="utf-8",
    )
    (sub_dir / "updates.jsonl").write_text("{}\n", encoding="utf-8")
    (parent_dir / "updates.jsonl").write_text(
        "\n".join(
            json.dumps(_grok_tool_call(parent_id, {"path": f"{worktree}/x.py"}))
            for _ in range(2)
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    entry = {
        "kind": "grok",
        "summary": "Assign worktree to grok instances",
        "project_path": str(repo),
        "project_name": repo.name,
        "runtime_session_id": subagent_id,
        "tmux_name": "acc-grok-title-test",
        "launch_env": {},
    }
    title = tracker_sessions.session_window_title(entry)
    assert worktree.name in title
    assert "no worktree" not in title


def test_grok_main_checkout_only_stays_no_worktree(tmp_path, monkeypatch):
    """Tool activity confined to the main checkout must not invent a worktree label."""
    repo, worktree = _repo_with_worktree(tmp_path)
    del worktree
    grok_home = tmp_path / "grok"
    session_id = "grok-main-only"
    session_dir = grok_home / "sessions" / "launch-dir" / session_id
    session_dir.mkdir(parents=True)
    records = [
        _grok_tool_call(session_id, {"target_file": f"{repo}/README.md"}),
        _grok_tool_call(session_id, {"command": f"cd {repo} && git status"}),
        _grok_tool_call(session_id, {"target_file": f"{repo}/src/main.py"}),
    ]
    (session_dir / "updates.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GROK_HOME", str(grok_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "grok", session_id, str(repo)
    ) == str(repo.resolve())
    title = tracker_sessions.session_window_title(
        {
            "kind": "grok",
            "summary": "Stay on main",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "tmux_name": "acc-grok-main-only",
            "launch_env": {},
        }
    )
    assert "no worktree" in title
