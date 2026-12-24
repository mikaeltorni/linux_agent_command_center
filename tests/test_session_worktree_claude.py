"""test_session_worktree checks: claude scenarios (split from tests/test_session_worktree.py)."""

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


def test_latest_worktree_for_kind_claude_uses_transcript_cwd(tmp_path, monkeypatch):
    """Claude Code per-record cwd must select a linked worktree for titles."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-session-1"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "cwd": str(repo), "message": "start"}),
                json.dumps({"type": "assistant", "cwd": str(worktree), "message": "moved"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_claude_tool_target_selects_worktree_when_record_cwd_stays_main(
    tmp_path, monkeypatch
):
    """Executed Claude tool paths beat the TUI's unchanged launch-directory cwd."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-tool-target"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "type": "assistant",
                "cwd": str(repo),
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {
                                "command": f"cd {worktree} && git status --short"
                            },
                        },
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": f"{worktree}/README.md"},
                        },
                    ],
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_claude_cold_scan_reads_worktree_evidence_before_tail_window(
    tmp_path, monkeypatch
):
    """A tracker restart scans the full transcript, not only its final 256 KiB."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-long-transcript"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    records = [
        {
            "type": "assistant",
            "cwd": str(repo),
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Edit",
                        "input": {"file_path": f"{worktree}/README.md"},
                    }
                ],
            },
        },
        {"type": "progress", "cwd": str(repo), "content": "x" * 300_000},
        {"type": "assistant", "cwd": str(repo), "message": "done"},
    ]
    transcript.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())


def test_claude_cold_scan_prefers_latest_linked_tool_target(tmp_path, monkeypatch):
    """A deliberate move to a second worktree must beat older frequent activity."""
    repo, first_worktree = _repo_with_worktree(tmp_path)
    latest_worktree = _add_worktree(repo, "latest_worktree")
    claude_home = tmp_path / "claude"
    session_id = "claude-moved-worktree"
    slug_dir = claude_home / "projects" / "-home-mk-projects-installation_scripts"
    slug_dir.mkdir(parents=True)
    records = []
    for index in range(5):
        records.append(
            {
                "type": "assistant",
                "cwd": str(repo),
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {
                                "file_path": f"{first_worktree}/src/old-{index}.py"
                            },
                        }
                    ],
                },
            }
        )
    records.append(
        {
            "type": "assistant",
            "cwd": str(repo),
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Read",
                        "input": {"file_path": f"{latest_worktree}/src/current.py"},
                    }
                ],
            },
        }
    )
    (slug_dir / f"{session_id}.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(latest_worktree.resolve())


def test_claude_linked_worktree_title_unaffected_by_grok_parent_climb(
    tmp_path, monkeypatch
):
    """Claude linked-worktree titles must keep working (no regression)."""
    repo, worktree = _repo_with_worktree(tmp_path)
    claude_home = tmp_path / "claude"
    session_id = "claude-regression-session"
    slug_dir = claude_home / "projects" / "-home-test-installation_scripts"
    slug_dir.mkdir(parents=True)
    (slug_dir / f"{session_id}.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "assistant",
                        "cwd": str(worktree),
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "tool_use",
                                    "name": "Read",
                                    "input": {"file_path": f"{worktree}/README.md"},
                                }
                            ],
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "assistant",
                        "cwd": str(worktree),
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "tool_use",
                                    "name": "Edit",
                                    "input": {"file_path": f"{worktree}/src/a.py"},
                                }
                            ],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))
    monkeypatch.setattr(tracker_sessions, "tmux_has_session", lambda _name: False)

    assert session_worktree.latest_worktree_for_kind(
        "claude", session_id, str(repo)
    ) == str(worktree.resolve())
    title = tracker_sessions.session_window_title(
        {
            "kind": "claude",
            "summary": "Claude keeps worktree",
            "project_path": str(repo),
            "runtime_session_id": session_id,
            "tmux_name": "acc-claude-regression",
            "launch_env": {},
        }
    )
    assert worktree.name in title
    assert "no worktree" not in title


def test_claude_linked_worktrees_include_subagent_transcripts(tmp_path, monkeypatch):
    """Linked worktree discovery includes Claude Code subagent transcripts under subagents/.

    Parameters: tmp_path - isolated repos and Claude home; monkeypatch - env patcher.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, parent_wt = _repo_with_worktree(tmp_path)
    _other_repo, subagent_wt = _other_repo_with_worktree(tmp_path, "claude_sub")
    claude_home = tmp_path / "claude"
    session_id = "claude-parent-subagent"
    slug_dir = claude_home / "projects" / "-home-mk-projects-main"
    sub_dir = slug_dir / session_id / "subagents"
    sub_dir.mkdir(parents=True)
    (slug_dir / f"{session_id}.jsonl").write_text(
        json.dumps({"type": "assistant", "cwd": str(parent_wt), "message": "parent"}) + "\n",
        encoding="utf-8",
    )
    (sub_dir / "agent-sub1.jsonl").write_text(
        json.dumps({
            "type": "assistant",
            "cwd": str(repo),
            "message": {
                "role": "assistant",
                "content": [{
                    "type": "tool_use",
                    "name": "Edit",
                    "input": {"file_path": f"{subagent_wt}/README.md"},
                }],
            },
        }) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))

    roots = session_worktree.linked_worktrees_for_kind("claude", session_id, str(repo))
    assert roots == sorted([str(parent_wt.resolve()), str(subagent_wt.resolve())])
    print(None)


def test_unchanged_claude_transcript_is_not_reread(tmp_path, monkeypatch):
    """Later lookups must parse only transcripts that changed.

    Parameters: tmp_path - isolated repository and home; monkeypatch - environment fixture.
    Returns: None.
    """
    print(f"tmp_path={tmp_path} monkeypatch={monkeypatch}")
    repo, worktree = _repo_with_worktree(tmp_path)
    second = _add_worktree(repo, "second-tree")
    claude_home = tmp_path / "claude"
    session_id = "claude-unchanged"
    slug_dir = claude_home / "projects" / "-repo"
    slug_dir.mkdir(parents=True)
    transcript = slug_dir / f"{session_id}.jsonl"
    transcript.write_text(
        json.dumps({"type": "user", "cwd": str(worktree)}) + "\n", encoding="utf-8"
    )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude_home))
    reads = []
    original = session_worktree._tail_lines

    def counted(path, *args):
        """Record one tail read.

        Parameters: path - transcript; args - optional byte limit.
        Returns: the transcript's trailing lines.
        """
        print(f"path={path} args={args}")
        reads.append(path)
        result = original(path, *args)
        print(result)
        return result

    monkeypatch.setattr(session_worktree, "_tail_lines", counted)

    def lookup():
        """Resolve the session's current worktree.

        Parameters: none.
        Returns: the selected worktree path.
        """
        print("parameters=none")
        result = session_worktree.latest_worktree_for_kind(
            "claude", session_id, str(repo)
        )
        print(result)
        return result

    assert [lookup() for _ in range(4)] == [str(worktree.resolve())] * 4
    assert len(reads) == 1

    with transcript.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"type": "user", "cwd": str(second)}) + "\n")
    assert [lookup() for _ in range(2)] == [str(Path(second).resolve())] * 2
    assert len(reads) == 2

    _git(repo, "worktree", "remove", "--force", str(second))
    assert lookup() == str(worktree.resolve())
    print(None)
