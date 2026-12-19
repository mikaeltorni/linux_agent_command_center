"""test_session_worktree checks: antigravity scenarios (split from tests/test_session_worktree.py)."""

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


def test_latest_worktree_for_kind_antigravity_scans_transcript_tool_calls(tmp_path, monkeypatch):
    """Antigravity scans PLANNER_RESPONSE tool_calls, ignores outputs, and tracks multiple worktrees.

    Parameters: tmp_path - isolated repos and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    _other_repo, ignored_wt = _other_repo_with_worktree(tmp_path)
    second_wt = _add_worktree(repo, "repo-wt-second")
    ag_home = tmp_path / "antigravity-cli"
    session_id = "4370679c-7dfc-4aee-a9bf-991b90862e28"
    _write_antigravity_transcript(
        ag_home,
        session_id,
        worktree,
        repo,
        ignored_worktree=ignored_wt,
        second_worktree=second_wt,
    )
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))

    assert session_worktree.latest_worktree_for_kind(
        "antigravity", session_id, str(repo), ""
    ) == str(second_wt.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "antigravity", session_id, str(repo), ""
    ) == sorted([str(worktree.resolve()), str(second_wt.resolve())])
    print(None)


def test_latest_worktree_for_kind_antigravity_compact_fallback_and_validation(tmp_path, monkeypatch):
    """Antigravity falls back to transcript.jsonl, stays on main without worktree, and rejects traversal ids.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    ag_home = tmp_path / "antigravity-cli"
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))

    compact_id = "compact-only-session"
    _write_antigravity_transcript(ag_home, compact_id, worktree, repo, compact_only=True)
    assert session_worktree.latest_worktree_for_kind(
        "antigravity", compact_id, str(repo), ""
    ) == str(worktree.resolve())

    plain_id = "antigravity-plain-session"
    plain_logs = ag_home / "brain" / plain_id / ".system_generated" / "logs"
    plain_logs.mkdir(parents=True)
    (plain_logs / "transcript_full.jsonl").write_text(
        json.dumps(
            {
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(repo / "README.md")}}
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert session_worktree.latest_worktree_for_kind(
        "antigravity", plain_id, str(repo), ""
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "antigravity", plain_id, str(repo), ""
    ) == []

    assert session_worktree.latest_worktree_for_kind(
        "antigravity", "../escape", str(repo), ""
    ) == str(repo.resolve())
    assert session_worktree.linked_worktrees_for_kind(
        "antigravity", "../escape", str(repo), ""
    ) == []
    print(None)


def test_antigravity_session_window_title_and_live_rescan(tmp_path, monkeypatch):
    """Antigravity window title and live rescan replace no worktree with the active linked worktree.

    Parameters: tmp_path - isolated repo and Antigravity home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    second_wt = _add_worktree(repo, "repo-wt-two")
    ag_home = tmp_path / "antigravity-cli"
    session_id = "04717898-7487-4e09-a4c8-95f8cbbe6380"
    transcript = _write_antigravity_transcript(
        ag_home, session_id, worktree, repo, second_worktree=second_wt
    )
    with transcript.open("a", encoding="utf-8") as stream:
        stream.write(
            json.dumps({
                "step_index": 4,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "write_file", "args": {"Path": str(worktree / "first.py"), "Content": "ok"}},
                ],
            }) + "\n"
        )
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: True)
    monkeypatch.setattr(tracker_sessions, "tmux_pane_cwd", lambda _name: str(repo))

    entry = {
        "id": "f8ca68c340924fbca182da5f884a6018",
        "tmux_name": "acc-antigravity-f8ca68c34092",
        "kind": "antigravity",
        "project_path": str(repo),
        "runtime_session_id": session_id,
        "summary": "Review queue stuck investigation",
        "launch_env": {},
    }
    title = tracker_sessions.session_window_title(entry)
    assert worktree.name in title or second_wt.name in title
    assert "no worktree" not in title
    assert "·2" in title

    applied = []
    monkeypatch.setattr(tracker_sessions, "remember_session_monitors", lambda *_a, **_kw: None)
    monkeypatch.setattr(tracker_sessions, "_place_discovered_session_project", lambda _e: None)
    updated = tracker_sessions.rescan_live_session_titles(
        list_entries=lambda: [entry],
        is_live=lambda _name: True,
        read_title=lambda _name: "Review queue stuck investigation - no worktree",
        write_title=lambda name, new_title: applied.append((name, new_title)),
    )
    assert updated == 1
    assert applied == [("acc-antigravity-f8ca68c34092", title)]
    print(None)


def test_workflow_review_worktrees_antigravity_transcript_edit_fallback(tmp_path, monkeypatch):
    """Antigravity review attribution falls back to edit_file/write_file tool calls when plan omits section.

    Parameters: tmp_path - isolated repos, Antigravity home, and plan; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, read_only_wt = _repo_with_worktree(tmp_path)
    edited_wt = _add_worktree(repo, "repo-wt-edited")
    second_edited_wt = _add_worktree(repo, "repo-wt-edited-two")
    ag_home = tmp_path / "antigravity-cli"
    monkeypatch.setenv("ANTIGRAVITY_HOME", str(ag_home))
    monkeypatch.setenv("CODEX_AGENT_TRACKER_STATE_DIR", str(tmp_path / "state"))

    plan = tmp_path / "state" / "workflow" / "ag-ed.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# Workflow\n\n## Tasks\n| 1 | Investigate | complete | ok |\n", encoding="utf-8")

    # 1. Read-only transcript (read_file + run_command only) must NOT attribute a review worktree.
    ro_id = "ag-readonly-session"
    ro_logs = ag_home / "brain" / ro_id / ".system_generated" / "logs"
    ro_logs.mkdir(parents=True)
    (ro_logs / "transcript_full.jsonl").write_text(
        "\n".join([
            json.dumps({
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(read_only_wt / "README.md")}},
                    {"name": "run_command", "args": {"CommandLine": f"git -C {read_only_wt} status"}},
                    {"name": "write_file", "args": {"Path": str(plan), "Content": "# plan"}},
                    {"name": "edit_file", "args": {"Path": str(repo / "README.md"), "Target": "a", "Replacement": "b"}},
                ],
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    ro_row = {
        "id": "ag-ro",
        "kind": "antigravity",
        "project_path": str(repo),
        "runtime_session_id": ro_id,
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan.with_name("ag-ro.md"))},
    }
    plan.with_name("ag-ro.md").write_text("# Workflow\n", encoding="utf-8")
    assert session_worktree.workflow_review_worktrees(ro_row) == ()

    # 2. Transcript with edit_file and write_file in linked worktrees attributes only those edited worktrees.
    ed_id = "ag-edited-session"
    ed_logs = ag_home / "brain" / ed_id / ".system_generated" / "logs"
    ed_logs.mkdir(parents=True)
    (ed_logs / "transcript_full.jsonl").write_text(
        "\n".join([
            json.dumps({
                "type": "PLANNER_RESPONSE",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(read_only_wt / "README.md")}},
                    {"name": "edit_file", "args": {"Path": json.dumps(str(edited_wt / "a.py")), "Target": "x", "Replacement": "y"}},
                    {"name": "write_file", "args": {"Path": str(second_edited_wt / "b.py"), "Content": "ok"}},
                    {"name": "write_file", "args": {"Path": str(plan), "Content": "# plan"}},
                ],
            }),
            json.dumps({
                "type": "GENERIC",
                "content": f"Output mentioning {read_only_wt}",
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    ed_row = {
        "id": "ag-ed",
        "kind": "antigravity",
        "project_path": str(repo),
        "runtime_session_id": ed_id,
        "launch_env": {"ACC_WORKFLOW_FILE": str(plan)},
    }
    assert session_worktree.workflow_review_worktrees(ed_row) == tuple(
        sorted([str(edited_wt.resolve()), str(second_edited_wt.resolve())])
    )

    # 3. Explicit ## Edited worktrees in the plan takes precedence over transcript fallback.
    plan.write_text(f"# Workflow\n\n## Edited worktrees\n- `{read_only_wt.resolve()}`\n", encoding="utf-8")
    assert session_worktree.workflow_review_worktrees(ed_row) == (str(read_only_wt.resolve()),)

    # 4. Path-traversal runtime_session_id is rejected safely.
    bad_row = {
        "id": "ag-bad",
        "kind": "antigravity",
        "runtime_session_id": "../escape",
        "launch_env": {},
    }
    assert session_worktree.workflow_review_worktrees(bad_row) == ()
    print(None)
